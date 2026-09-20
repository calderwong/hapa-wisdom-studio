from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from .db import Database, json_dump, json_load, new_id, utc_now
from .memory_role_contract import (
    DIMENSIONS as MEMORY_ROLE_DIMENSIONS,
    PROMPT_REVISION as MEMORY_ROLE_PROMPT_REVISION,
    QUALIFICATION_VERSION as MEMORY_ROLE_QUALIFICATION_VERSION,
    RECEIPT_VERSION as MEMORY_ROLE_RECEIPT_VERSION,
    build_request as build_memory_role_request,
    digest_json as memory_role_digest_json,
    model_prompt as memory_role_model_prompt,
)
from .providers import ProviderRuntimeError
from .recollection_contract import (
    PROMPT_REVISION as RECOLLECTION_PROMPT_REVISION,
    RECORD_VERSION as RECOLLECTION_VERSION,
    REQUEST_VERSION as RECOLLECTION_REQUEST_VERSION,
    RecollectionContractError,
    digest_json as recollection_digest_json,
    model_prompt as recollection_model_prompt,
    validate_result as validate_recollection_result,
)


IMPORT_VERSION = "hapa.experience-import.v1"
OCCURRENCE_VERSION = "hapa.experience-occurrence.v1"
CAPSULE_VERSION = "hapa.evidence-capsule.v2"
ASSERTION_RECONCILIATION_VERSION = "hapa.assertion-reconciliation.v1"
ARTIFACT_VERSION = "hapa.memory-artifact.v1"
STRUCTURED_STATE_VERSION = "hapa.structured-perspective-state.v1"
COMPACTION_NODE_VERSION = "hapa.memory-compaction-node.v1"
COMPACTION_INVALIDATION_VERSION = "hapa.memory-compaction-invalidation.v1"
COMPACTION_RETRIEVAL_VERSION = "hapa.memory-compaction-retrieval-evaluation.v1"
INHERITANCE_PACKET_VERSION = "hapa.inheritance-packet.v1"
GENERATED_RECOLLECTION_VERSION = RECOLLECTION_VERSION
PACKET_VERSION = "hapa.context-packet-manifest.v1"
INSPECTOR_ANNOTATION_VERSION = "hapa.memory-inspector-annotation.v1"
PARSER_VERSION = "hapa.codex-rollout-parser.v3"
TOOL_CALL_TYPES = {
    "custom_tool_call",
    "function_call",
    "tool_search_call",
    "web_search_call",
    "image_generation_call",
}
TOOL_RESULT_TYPES = {
    "custom_tool_call_output",
    "function_call_output",
    "tool_search_output",
}

LENSES = {
    "red",
    "blue",
    "green",
    "structured-perspective-state",
    "generated-recollection",
    "episode",
    "phase",
    "epoch",
    "root",
}
REALMS = {"real-interaction", "project", "fictional-universe", "simulation"}
EVIDENCE_STATUSES = {
    "observed-occurrence",
    "speaker-asserted",
    "inferred",
    "contradicted",
    "unknown",
}
ASSERTION_KINDS = {"claim", "belief", "hypothesis", "unknown", "absence"}
ASSERTION_RELATIONS = {"conflicts", "supersedes"}
STRUCTURED_STATE_KINDS = (
    "entities", "relationships", "chronology", "branches", "goals",
    "commitments", "questions", "risks", "decisions", "observations",
)
STRUCTURED_STATE_STATUSES = {
    "entities": {"observed", "proposed", "disputed", "retired", "unknown"},
    "relationships": {"observed", "proposed", "disputed", "ended", "unknown"},
    "chronology": {"observed", "proposed", "disputed", "superseded", "unknown"},
    "branches": {"current", "forked", "merged", "closed", "proposed", "unknown"},
    "goals": {"proposed", "accepted", "active", "completed", "canceled", "unknown"},
    "commitments": {"proposed", "accepted", "active", "completed", "canceled", "unknown"},
    "questions": {"open", "answered", "deferred", "canceled", "unknown"},
    "risks": {"open", "mitigated", "accepted", "realized", "dismissed", "unknown"},
    "decisions": {"proposed", "accepted", "rejected", "superseded", "reversed", "unknown"},
    "observations": {"observed", "claimed", "inferred", "contradicted", "unknown"},
}
STRUCTURED_TRANSITION_BOUND_STATUSES = {
    "entities": {"retired"},
    "relationships": {"ended"},
    "chronology": {"superseded"},
    "branches": {"current", "forked", "merged", "closed"},
    "goals": {"accepted", "active", "completed", "canceled"},
    "commitments": {"accepted", "active", "completed", "canceled"},
    "questions": {"answered", "canceled"},
    "risks": {"mitigated", "accepted", "realized", "dismissed"},
    "decisions": {"accepted", "rejected", "superseded", "reversed"},
    "observations": set(),
}
STRUCTURED_KNOWLEDGE_STATUSES = {"observed", "known", "believed", "misremembered", "expected", "unknown"}
STRUCTURED_TRUTH_STATUSES = {"observed", "speaker-asserted", "inferred", "contradicted", "unknown"}
COMPACTION_LEVELS = ("episode", "phase", "epoch", "root")
COMPACTION_CHILD_LEVEL = {"phase": "episode", "epoch": "phase", "root": "epoch"}
COMPACTION_INVALIDATION_REASONS = {
    "new-material", "changed-decision", "corrected-entity", "policy-change",
    "model-change", "drift-audit-failure", "source-revision-change",
}
SECRET_PATTERN = re.compile(
    r"(?i)(?:api[_-]?key|access[_-]?token|refresh[_-]?token|bearer|password|private[_-]?key)"
    r"\s*[:=]\s*[^\s,;]+"
)


class MemoryIntegrityError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _digest(value: Any) -> str:
    return _digest_bytes(json_dump(value).encode("utf-8"))


def _closed(
    value: Any,
    path: str,
    required: set[str],
    optional: set[str] | None = None,
) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise MemoryIntegrityError("memory_contract_invalid", f"{path} must be an object", status=400)
    missing = sorted(required - set(value))
    unknown = sorted(set(value) - required - (optional or set()))
    if missing or unknown:
        detail = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if unknown:
            detail.append("unsupported " + ", ".join(unknown))
        raise MemoryIntegrityError("memory_contract_invalid", f"{path} is not closed: {'; '.join(detail)}", status=400)
    return dict(value)


def _text(value: Any, path: str, maximum: int = 100_000, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or (not allow_empty and not value.strip()):
        raise MemoryIntegrityError("memory_contract_invalid", f"{path} must be text", status=400)
    if len(value) > maximum:
        raise MemoryIntegrityError("memory_contract_invalid", f"{path} is too long", status=400)
    return value


def _text_list(value: Any, path: str, maximum: int = 500) -> list[str]:
    if not isinstance(value, list):
        raise MemoryIntegrityError("memory_contract_invalid", f"{path} must be an array", status=400)
    result = [_text(item, f"{path}[{index}]", maximum) for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise MemoryIntegrityError("memory_contract_invalid", f"{path} must not contain duplicates", status=400)
    return result


def _redact(value: str) -> tuple[str, int]:
    redactions = 0

    def replace(_: re.Match[str]) -> str:
        nonlocal redactions
        redactions += 1
        return "[REDACTED_CREDENTIAL]"

    return SECRET_PATTERN.sub(replace, value), redactions


def _json_pointer(value: Any, pointer: str, path: str) -> Any:
    if pointer == "":
        return value
    if not pointer.startswith("/"):
        raise MemoryIntegrityError(
            "evidence_selector_invalid",
            f"{path} must be an RFC 6901 JSON Pointer",
            status=400,
        )
    current = value
    for raw_token in pointer[1:].split("/"):
        if re.search(r"~(?:[^01]|$)", raw_token):
            raise MemoryIntegrityError(
                "evidence_selector_invalid",
                f"{path} contains an invalid JSON Pointer escape",
                status=400,
            )
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(current, list):
            if not token.isdigit() or int(token) >= len(current):
                raise MemoryIntegrityError(
                    "evidence_fabricated",
                    f"{path} does not resolve in the selected representation",
                    status=400,
                )
            current = current[int(token)]
        elif isinstance(current, dict) and token in current:
            current = current[token]
        else:
            raise MemoryIntegrityError(
                "evidence_fabricated",
                f"{path} does not resolve in the selected representation",
                status=400,
            )
    return current


def _json_data(value: Any, path: str) -> Any:
    if value is None or isinstance(value, (bool, str, int)):
        return _copy(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise MemoryIntegrityError("memory_contract_invalid", f"{path} must be finite JSON data", status=400)
        return value
    if isinstance(value, list):
        return [_json_data(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        if not all(isinstance(key, str) for key in value):
            raise MemoryIntegrityError("memory_contract_invalid", f"{path} keys must be strings", status=400)
        return {key: _json_data(item, f"{path}.{key}") for key, item in value.items()}
    raise MemoryIntegrityError("memory_contract_invalid", f"{path} must be JSON data", status=400)


def _message_text(payload: Mapping[str, Any]) -> str:
    content = payload.get("content")
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict) and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "\n".join(parts)


def _is_human_user_message(text: str) -> bool:
    remainder = text.strip()
    wrapper_names = ("recommended_plugins", "environment_context", "in-app-browser-context")
    changed = True
    while changed:
        changed = False
        for name in wrapper_names:
            match = re.match(rf"^<{name}(?:\s[^>]*)?>.*?</{name}>\s*", remainder, re.DOTALL)
            if match:
                remainder = remainder[match.end():].strip()
                changed = True
    if remainder.startswith("## My request:"):
        remainder = remainder[len("## My request:"):].strip()
    return bool(remainder)


def _native_event_id(item: Mapping[str, Any], source_order: int) -> str:
    payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
    payload_type = str(payload.get("type") or item.get("type") or "event")
    for key in ("id", "call_id"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return f"{payload_type}:{key}:{value}"
    nested_item = payload.get("item")
    if isinstance(nested_item, dict):
        nested_id = nested_item.get("id") or nested_item.get("client_id")
        if isinstance(nested_id, str) and nested_id:
            return f"{payload_type}:nested-item-id:{nested_id}"
    comp_hash = payload.get("comp_hash")
    if isinstance(comp_hash, str) and comp_hash:
        return f"{payload_type}:comp-hash:{comp_hash}"
    if payload_type in {"task_started", "task_complete"}:
        turn_id = payload.get("turn_id")
        if isinstance(turn_id, str) and turn_id:
            return f"{payload_type}:turn-id:{turn_id}"
    item_id = item.get("id")
    if isinstance(item_id, str) and item_id:
        return f"{payload_type}:item-id:{item_id}"
    return f"{payload_type}:source-order:{source_order}"


def _attachment_references(payload: Mapping[str, Any]) -> list[dict[str, Any]]:
    content = payload.get("content")
    if not isinstance(content, list):
        return []
    result: list[dict[str, Any]] = []
    text_block_types = {"text", "input_text", "output_text"}
    for index, block in enumerate(content):
        if not isinstance(block, dict):
            continue
        block_type = str(block.get("type") or "unknown")
        if block_type in text_block_types:
            continue
        source_value = next((
            block.get(key) for key in ("image_url", "url", "file_id", "path", "data")
            if block.get(key) is not None
        ), None)
        if isinstance(source_value, str) and source_value.startswith("data:"):
            availability = "embedded-in-raw-source"
        elif source_value is not None:
            availability = "referenced-not-opened"
        else:
            availability = "metadata-only"
        result.append({
            "index": index,
            "blockType": block_type,
            "mediaType": block.get("mime_type") or block.get("media_type"),
            "name": block.get("name") if isinstance(block.get("name"), str) else None,
            "availability": availability,
            "rawBlockDigest": _digest(block),
        })
    return result


def _normalized_codex_payload(item: Mapping[str, Any]) -> tuple[str, str, str, str | None]:
    event_type = str(item.get("type") or "unknown")
    payload = item.get("payload")
    if not isinstance(payload, dict):
        return "system-event", event_type, json_dump({"type": event_type}), None
    payload_type = str(payload.get("type") or event_type)
    native_parent = payload.get("call_id") or payload.get("turn_id") or payload.get("root_turn_id")
    if payload_type == "message":
        role = str(payload.get("role") or "unknown")
        return role, payload_type, _message_text(payload), str(native_parent) if native_parent else None
    if payload_type == "reasoning":
        summary = payload.get("summary")
        safe = summary if isinstance(summary, list) else []
        return "assistant-reasoning-unavailable", payload_type, json_dump({
            "availability": "encrypted-unavailable",
            "summary": safe,
        }), str(native_parent) if native_parent else None
    if payload_type in TOOL_CALL_TYPES:
        safe = {
            key: payload.get(key)
            for key in ("id", "call_id", "name", "status", "input", "arguments", "query")
            if key in payload
        }
        return "assistant-tool-call", payload_type, json_dump(safe), str(native_parent) if native_parent else None
    if payload_type in TOOL_RESULT_TYPES:
        safe = {
            key: payload.get(key)
            for key in ("id", "call_id", "status", "output")
            if key in payload
        }
        return "tool", payload_type, json_dump(safe), str(native_parent) if native_parent else None
    allowed = {
        key: payload.get(key)
        for key in ("type", "turn_id", "root_turn_id", "started_at", "completed_at", "duration_ms")
        if key in payload
    }
    return "system-event", payload_type, json_dump(allowed), str(native_parent) if native_parent else None


def inspect_codex_rollout(source: str | Path) -> dict[str, Any]:
    """Inspect native structure without returning conversation bodies."""
    path = Path(source).expanduser().resolve()
    if not path.is_file() or path.is_symlink():
        raise MemoryIntegrityError("memory_source_invalid", "source must be a regular non-symlink file", status=400)
    raw = path.read_bytes()
    lines = raw.splitlines()
    blob_digest = _digest_bytes(raw)
    session_id: str | None = None
    session_source: Any = None
    counts = {
        "actualMessageCount": 0,
        "userMessageCount": 0,
        "humanUserMessageCount": 0,
        "syntheticUserMessageCount": 0,
        "assistantMessageCount": 0,
        "developerMessageCount": 0,
        "systemMessageCount": 0,
        "toolCallCount": 0,
        "toolResultCount": 0,
        "toolCallTypeCounts": {},
        "toolResultTypeCounts": {},
        "encryptedReasoningCount": 0,
        "attachmentReferenceCount": 0,
        "taskStartedCount": 0,
        "taskCompleteCount": 0,
        "hapaRelevantMessageCount": 0,
        "hapaRelevantUserMessageCount": 0,
        "hapaRelevantAssistantMessageCount": 0,
    }
    top_level_types: dict[str, int] = {}
    payload_types: dict[str, int] = {}
    first_source_time: str | None = None
    last_source_time: str | None = None
    text_block_types = {"text", "input_text", "output_text"}
    for line_number, line in enumerate(lines, start=1):
        try:
            item = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise MemoryIntegrityError(
                "memory_source_invalid", f"Codex JSONL line {line_number} is invalid", status=400
            ) from error
        if not isinstance(item, dict):
            raise MemoryIntegrityError(
                "memory_source_invalid", f"Codex JSONL line {line_number} is not an object", status=400
            )
        item_type = str(item.get("type") or "unknown")
        top_level_types[item_type] = top_level_types.get(item_type, 0) + 1
        timestamp = item.get("timestamp")
        if isinstance(timestamp, str):
            first_source_time = first_source_time or timestamp
            last_source_time = timestamp
        payload = item.get("payload")
        if not isinstance(payload, dict):
            continue
        if item_type == "session_meta":
            candidate = payload.get("session_id") or payload.get("id")
            if isinstance(candidate, str) and candidate:
                session_id = candidate
            session_source = payload.get("source")
        payload_type = str(payload.get("type") or item_type)
        payload_types[payload_type] = payload_types.get(payload_type, 0) + 1
        if payload_type == "message":
            role = str(payload.get("role") or "unknown")
            role_key = {
                "user": "userMessageCount",
                "assistant": "assistantMessageCount",
                "developer": "developerMessageCount",
                "system": "systemMessageCount",
            }.get(role)
            if role_key:
                counts[role_key] += 1
            message_text = _message_text(payload)
            human_user = role == "user" and _is_human_user_message(message_text)
            if role == "user":
                counts["humanUserMessageCount" if human_user else "syntheticUserMessageCount"] += 1
            if role == "assistant" or human_user:
                counts["actualMessageCount"] += 1
                if re.search(r"\bhapa\b", message_text, re.IGNORECASE):
                    counts["hapaRelevantMessageCount"] += 1
                    if human_user:
                        counts["hapaRelevantUserMessageCount"] += 1
                    elif role == "assistant":
                        counts["hapaRelevantAssistantMessageCount"] += 1
            content = payload.get("content")
            if isinstance(content, list):
                counts["attachmentReferenceCount"] += sum(
                    1 for block in content
                    if isinstance(block, dict) and str(block.get("type") or "unknown") not in text_block_types
                )
        elif payload_type in TOOL_CALL_TYPES:
            counts["toolCallCount"] += 1
            tool_call_counts = counts["toolCallTypeCounts"]
            tool_call_counts[payload_type] = tool_call_counts.get(payload_type, 0) + 1
        elif payload_type in TOOL_RESULT_TYPES:
            counts["toolResultCount"] += 1
            tool_result_counts = counts["toolResultTypeCounts"]
            tool_result_counts[payload_type] = tool_result_counts.get(payload_type, 0) + 1
        elif payload_type == "reasoning":
            counts["encryptedReasoningCount"] += 1
        elif payload_type == "task_started":
            counts["taskStartedCount"] += 1
        elif payload_type == "task_complete":
            counts["taskCompleteCount"] += 1
    return {
        "schemaVersion": "hapa.codex-rollout-inventory.v1",
        "provider": "codex",
        "sourcePath": str(path),
        "blobDigest": blob_digest,
        "byteCount": len(raw),
        "sourceLineCount": len(lines),
        "nativeConversationId": session_id or f"codex-session-{blob_digest[:24]}",
        "sessionSource": session_source,
        "isSubagent": isinstance(session_source, dict) and "subagent" in session_source,
        "firstSourceTime": first_source_time,
        "lastSourceTime": last_source_time,
        **counts,
        "topLevelTypeCounts": dict(sorted(top_level_types.items())),
        "payloadTypeCounts": dict(sorted(payload_types.items())),
        "contentReturned": False,
    }


def inventory_codex_rollouts(
    source_root: str | Path,
    *,
    minimum_messages: int = 80,
    maximum_messages: int = 140,
    limit: int = 50,
) -> dict[str, Any]:
    root = Path(source_root).expanduser().resolve()
    if not root.is_dir() or root.is_symlink():
        raise MemoryIntegrityError("memory_source_invalid", "inventory root must be a directory", status=400)
    if minimum_messages < 1 or maximum_messages < minimum_messages or limit < 1 or limit > 500:
        raise MemoryIntegrityError("memory_contract_invalid", "inventory bounds are invalid", status=400)
    inspected: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for path in sorted(root.rglob("*.jsonl")):
        try:
            inspected.append(inspect_codex_rollout(path))
        except MemoryIntegrityError as error:
            failures.append({"sourcePath": str(path), "code": error.code})
    eligible = [
        item for item in inspected
        if minimum_messages <= item["actualMessageCount"] <= maximum_messages
        and item["hapaRelevantUserMessageCount"] > 0
        and not item["isSubagent"]
    ]
    eligible.sort(key=lambda item: (
        abs(item["actualMessageCount"] - 100),
        -(item["hapaRelevantMessageCount"]),
        item["lastSourceTime"] or "",
    ))
    return {
        "schemaVersion": "hapa.memory-source-inventory.v1",
        "provider": "codex",
        "sourceRoot": str(root),
        "inspectedFileCount": len(inspected),
        "failedFileCount": len(failures),
        "eligibleFileCount": len(eligible),
        "selectionRule": {
            "minimumActualMessages": minimum_messages,
            "maximumActualMessages": maximum_messages,
            "requiresHapaRelevantMessage": True,
            "requiresHapaRelevantUserMessage": True,
            "excludesSubagents": True,
            "excludesSyntheticEnvironmentOnlyUserRecords": True,
            "preferredActualMessages": 100,
        },
        "candidates": eligible[:limit],
        "failures": failures[:limit],
        "contentReturned": False,
        "completeClaim": False,
    }


class MemoryStore:
    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS memory_source_blobs (
              digest TEXT PRIMARY KEY,
              media_type TEXT NOT NULL,
              byte_count INTEGER NOT NULL,
              content BLOB NOT NULL,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_imports (
              import_id TEXT PRIMARY KEY,
              provider TEXT NOT NULL,
              parser_version TEXT NOT NULL,
              blob_digest TEXT NOT NULL REFERENCES memory_source_blobs(digest),
              native_conversation_id TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_occurrences (
              occurrence_id TEXT PRIMARY KEY,
              provider TEXT NOT NULL,
              native_conversation_id TEXT NOT NULL,
              native_event_id TEXT NOT NULL,
              source_order INTEGER NOT NULL,
              source_time TEXT,
              role TEXT NOT NULL,
              event_type TEXT NOT NULL,
              parent_native_event_id TEXT,
              representation_id TEXT NOT NULL UNIQUE,
              normalized_text TEXT NOT NULL,
              normalized_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL,
              UNIQUE(provider,native_conversation_id,native_event_id)
            );
            CREATE INDEX IF NOT EXISTS idx_memory_occurrence_order
              ON memory_occurrences(provider,native_conversation_id,source_order);
            CREATE TABLE IF NOT EXISTS memory_occurrence_witnesses (
              witness_id TEXT PRIMARY KEY,
              import_id TEXT NOT NULL REFERENCES memory_imports(import_id),
              occurrence_id TEXT NOT NULL REFERENCES memory_occurrences(occurrence_id),
              source_line INTEGER NOT NULL,
              raw_line_digest TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(import_id,source_line)
            );
            CREATE TABLE IF NOT EXISTS memory_occurrence_representations (
              representation_id TEXT PRIMARY KEY,
              occurrence_id TEXT NOT NULL REFERENCES memory_occurrences(occurrence_id),
              parser_version TEXT NOT NULL,
              normalized_text TEXT NOT NULL,
              normalized_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_representation_occurrence
              ON memory_occurrence_representations(occurrence_id,created_at,representation_id);
            CREATE TABLE IF NOT EXISTS memory_witness_representations (
              witness_id TEXT PRIMARY KEY REFERENCES memory_occurrence_witnesses(witness_id),
              representation_id TEXT NOT NULL REFERENCES memory_occurrence_representations(representation_id),
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_evidence_capsules (
              capsule_id TEXT PRIMARY KEY,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_assertion_reconciliations (
              reconciliation_id TEXT PRIMARY KEY,
              realm TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_artifacts (
              artifact_id TEXT PRIMARY KEY,
              lens TEXT NOT NULL,
              input_snapshot_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_artifact_lens
              ON memory_artifacts(lens,created_at);
            CREATE TABLE IF NOT EXISTS memory_role_receipts (
              receipt_id TEXT PRIMARY KEY,
              qualification_run_id TEXT NOT NULL,
              execution_id TEXT NOT NULL UNIQUE,
              role TEXT NOT NULL,
              outcome TEXT NOT NULL,
              input_snapshot_digest TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_role_receipt_run
              ON memory_role_receipts(qualification_run_id,role,created_at);
            CREATE TABLE IF NOT EXISTS memory_role_qualifications (
              qualification_id TEXT PRIMARY KEY,
              qualification_run_id TEXT NOT NULL UNIQUE,
              status TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_structured_states (
              state_id TEXT PRIMARY KEY,
              qualification_id TEXT NOT NULL REFERENCES memory_role_qualifications(qualification_id),
              character_instance_id TEXT NOT NULL,
              realm TEXT NOT NULL,
              timeline TEXT,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_structured_state_character
              ON memory_structured_states(character_instance_id,realm,timeline,created_at);
            CREATE TABLE IF NOT EXISTS memory_compaction_manifests (
              manifest_id TEXT PRIMARY KEY,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_compaction_nodes (
              node_id TEXT PRIMARY KEY,
              manifest_id TEXT NOT NULL REFERENCES memory_compaction_manifests(manifest_id),
              level TEXT NOT NULL,
              realm TEXT NOT NULL,
              timeline TEXT,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_compaction_scope
              ON memory_compaction_nodes(level,realm,timeline,created_at);
            CREATE TABLE IF NOT EXISTS memory_compaction_invalidations (
              invalidation_id TEXT PRIMARY KEY,
              node_id TEXT NOT NULL REFERENCES memory_compaction_nodes(node_id),
              reason TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_memory_compaction_invalidation_node
              ON memory_compaction_invalidations(node_id,created_at);
            CREATE TABLE IF NOT EXISTS memory_compaction_retrieval_evaluations (
              evaluation_id TEXT PRIMARY KEY,
              root_node_id TEXT NOT NULL REFERENCES memory_compaction_nodes(node_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_inheritance_packets (
              packet_id TEXT PRIMARY KEY,
              root_node_id TEXT NOT NULL REFERENCES memory_compaction_nodes(node_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_generated_recollections (
              generation_id TEXT PRIMARY KEY,
              packet_id TEXT NOT NULL REFERENCES memory_inheritance_packets(packet_id),
              artifact_id TEXT NOT NULL REFERENCES memory_artifacts(artifact_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_packets (
              packet_id TEXT PRIMARY KEY,
              packet_kind TEXT NOT NULL,
              root_artifact_id TEXT NOT NULL REFERENCES memory_artifacts(artifact_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS memory_inspector_annotations (
              annotation_id TEXT PRIMARY KEY,
              target_type TEXT NOT NULL,
              target_id TEXT NOT NULL,
              entry_kind TEXT NOT NULL CHECK(entry_kind IN ('annotation','proposal','decision')),
              parent_annotation_id TEXT REFERENCES memory_inspector_annotations(annotation_id),
              client_request_id TEXT NOT NULL,
              actor_id TEXT NOT NULL,
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL,
              UNIQUE(actor_id,client_request_id)
            );
            CREATE INDEX IF NOT EXISTS idx_memory_inspector_annotation_target
              ON memory_inspector_annotations(target_type,target_id,created_at,annotation_id);
            """
        )
        for table in (
            "memory_source_blobs",
            "memory_imports",
            "memory_occurrences",
            "memory_occurrence_witnesses",
            "memory_occurrence_representations",
            "memory_witness_representations",
            "memory_evidence_capsules",
            "memory_assertion_reconciliations",
            "memory_artifacts",
            "memory_role_receipts",
            "memory_role_qualifications",
            "memory_structured_states",
            "memory_compaction_manifests",
            "memory_compaction_nodes",
            "memory_compaction_invalidations",
            "memory_compaction_retrieval_evaluations",
            "memory_inheritance_packets",
            "memory_generated_recollections",
            "memory_packets",
            "memory_inspector_annotations",
        ):
            self.db.connection.executescript(
                f"""
                CREATE TRIGGER IF NOT EXISTS {table}_no_update
                BEFORE UPDATE ON {table}
                BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;
                CREATE TRIGGER IF NOT EXISTS {table}_no_delete
                BEFORE DELETE ON {table}
                BEGIN SELECT RAISE(ABORT, '{table} is append-only'); END;
                """
            )
        self.db.connection.commit()

    def append_inspector_annotation(
        self,
        request: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        """Append an inspector note without mutating any inspected source."""
        value = _closed(
            request,
            "request",
            {
                "targetType", "targetId", "entryKind", "note", "rationale",
                "clientRequestId", "parentAnnotationId",
            },
        )
        target_type = value["targetType"]
        if target_type not in {
            "actual", "red", "blue", "green", "perspective", "structured-state",
            "compaction", "character-knowledge", "timeline", "canon-snapshot",
        }:
            raise MemoryIntegrityError(
                "memory_inspector_annotation_invalid",
                "request.targetType is unsupported",
                status=400,
            )
        entry_kind = value["entryKind"]
        if entry_kind not in {"annotation", "proposal", "decision"}:
            raise MemoryIntegrityError(
                "memory_inspector_annotation_invalid",
                "request.entryKind is unsupported",
                status=400,
            )
        target_id = _text(value["targetId"], "request.targetId", 500)
        target_exists = False
        if target_type == "actual":
            target_exists = target_id == "memory-actual-root"
        elif target_type in {"red", "blue", "green"}:
            target_exists = self.db.one(
                "SELECT artifact_id FROM memory_artifacts WHERE artifact_id=? AND lens=?",
                (target_id, target_type),
            ) is not None
        elif target_type in {"perspective", "structured-state"}:
            target_exists = self.db.one(
                "SELECT state_id FROM memory_structured_states WHERE state_id=?",
                (target_id,),
            ) is not None
        elif target_type == "compaction":
            target_exists = self.db.one(
                "SELECT node_id FROM memory_compaction_nodes WHERE node_id=?",
                (target_id,),
            ) is not None
        elif target_type == "character-knowledge":
            table = self.db.one(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_state_revisions'"
            )
            target_exists = bool(table) and self.db.one(
                "SELECT revision_id FROM knowledge_state_revisions WHERE revision_id=?",
                (target_id,),
            ) is not None
        elif target_type in {"timeline", "canon-snapshot"}:
            for row in self.db.all("SELECT record_json FROM memory_structured_states"):
                perspective = json_load(row["record_json"], {}).get("perspective", {})
                candidate = (
                    perspective.get("timeline")
                    if target_type == "timeline"
                    else perspective.get("canonSnapshotRef")
                )
                if candidate == target_id:
                    target_exists = True
                    break
        if not target_exists:
            raise MemoryIntegrityError(
                "memory_inspector_annotation_target_unknown",
                "inspector annotation target was not found in an authoritative store",
                status=404,
            )
        parent_annotation_id = value["parentAnnotationId"]
        if parent_annotation_id is not None:
            parent_annotation_id = _text(
                parent_annotation_id, "request.parentAnnotationId", 200
            )
            if self.db.one(
                "SELECT annotation_id FROM memory_inspector_annotations WHERE annotation_id=?",
                (parent_annotation_id,),
            ) is None:
                raise MemoryIntegrityError(
                    "memory_inspector_annotation_parent_unknown",
                    "parent inspector annotation was not found",
                    status=404,
                )
        identity = {
            "schemaVersion": INSPECTOR_ANNOTATION_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "targetType": target_type,
            "targetId": target_id,
            "entryKind": entry_kind,
            "note": _text(value["note"], "request.note", 8_000),
            "rationale": _text(value["rationale"], "request.rationale", 8_000),
            "clientRequestId": _text(value["clientRequestId"], "request.clientRequestId", 500),
            "parentAnnotationId": parent_annotation_id,
            "actorId": _text(actor_id, "actorId", 500),
            "status": {
                "annotation": "recorded-not-applied",
                "proposal": "candidate-not-applied",
                "decision": "decision-recorded-no-source-mutation",
            }[entry_kind],
            "authority": {
                "sourceMutationPerformed": False,
                "acceptedStateMutationPerformed": False,
                "canonMutationPerformed": False,
                "manuscriptMutationPerformed": False,
                "externalPublicationPerformed": False,
            },
        }
        annotation_id = f"memory-inspector-{entry_kind}-{_digest(identity)[:24]}"
        record = {
            **identity,
            "annotationId": annotation_id,
            "createdAt": utc_now(),
        }
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT record_json FROM memory_inspector_annotations WHERE actor_id=? AND client_request_id=?",
                (identity["actorId"], identity["clientRequestId"]),
            ).fetchone()
            if prior:
                existing = json_load(prior[0], {})
                if existing.get("annotationId") != annotation_id:
                    raise MemoryIntegrityError(
                        "memory_inspector_annotation_idempotency_conflict",
                        "clientRequestId was already used for a different inspector entry",
                        status=409,
                    )
                return {**existing, "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_inspector_annotations VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    annotation_id, identity["targetType"], identity["targetId"],
                    entry_kind, parent_annotation_id, identity["clientRequestId"],
                    identity["actorId"], json_dump(record), record["recordDigest"],
                    record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.inspector-entry-appended",
                "memory-inspector-annotation",
                annotation_id,
                {
                    "targetType": identity["targetType"],
                    "targetId": identity["targetId"],
                    "entryKind": entry_kind,
                    "recordDigest": record["recordDigest"],
                    "sourceMutationPerformed": False,
                },
                actor_id=identity["actorId"],
                correlation_id=identity["targetId"],
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def inspector_annotation(self, annotation_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_inspector_annotations WHERE annotation_id=?",
            (_text(annotation_id, "annotationId", 200),),
        )
        if row is None:
            raise MemoryIntegrityError(
                "memory_inspector_annotation_unknown",
                "inspector annotation was not found",
                status=404,
            )
        return json_load(row["record_json"], {})

    def inspector_annotations(
        self,
        *,
        target_type: str | None = None,
        target_id: str | None = None,
        limit: int = 200,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if target_type is not None:
            clauses.append("target_type=?")
            params.append(target_type)
        if target_id is not None:
            clauses.append("target_id=?")
            params.append(target_id)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        params.append(limit)
        rows = self.db.all(
            f"SELECT record_json FROM memory_inspector_annotations{where} ORDER BY created_at DESC,annotation_id DESC LIMIT ?",
            tuple(params),
        )
        return {
            "schemaVersion": "hapa.memory-inspector-annotation-list.v1",
            "targetType": target_type,
            "targetId": target_id,
            "items": [json_load(row["record_json"], {}) for row in rows],
            "count": len(rows),
            "authority": {
                "readOnlyProjection": True,
                "sourceMutationPerformed": False,
                "canonMutationPerformed": False,
            },
        }

    def import_codex_rollout(
        self,
        source: str | Path,
        *,
        realm: str = "real-interaction",
        authority_scope: str = "recorded-occurrence",
        title: str | None = None,
    ) -> dict[str, Any]:
        if realm not in REALMS:
            raise MemoryIntegrityError("memory_contract_invalid", "realm is unsupported", status=400)
        path = Path(source).expanduser().resolve()
        if not path.is_file() or path.is_symlink():
            raise MemoryIntegrityError("memory_source_invalid", "source must be a regular non-symlink file", status=400)
        raw = path.read_bytes()
        structural_inventory = inspect_codex_rollout(path)
        blob_digest = _digest_bytes(raw)
        lines = raw.splitlines()
        parsed: list[dict[str, Any]] = []
        session_id: str | None = None
        for index, line in enumerate(lines, start=1):
            try:
                item = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise MemoryIntegrityError(
                    "memory_source_invalid", f"Codex JSONL line {index} is invalid", status=400
                ) from error
            if not isinstance(item, dict):
                raise MemoryIntegrityError("memory_source_invalid", f"Codex JSONL line {index} is not an object", status=400)
            payload = item.get("payload")
            if item.get("type") == "session_meta" and isinstance(payload, dict):
                candidate = payload.get("session_id") or payload.get("id")
                if isinstance(candidate, str) and candidate:
                    session_id = candidate
            parsed.append(item)
        if not session_id:
            session_id = f"codex-session-{blob_digest[:24]}"
        import_identity = {
            "schemaVersion": IMPORT_VERSION,
            "provider": "codex",
            "parserVersion": PARSER_VERSION,
            "blobDigest": blob_digest,
            "nativeConversationId": session_id,
            "realm": realm,
            "authorityScope": authority_scope,
        }
        import_id = f"memory-import-{_digest(import_identity)[:24]}"
        prior = self.db.one("SELECT record_json FROM memory_imports WHERE import_id=?", (import_id,))
        if prior:
            result = json_load(prior["record_json"], {})
            return {**result, "idempotentReplay": True}

        created_at = utc_now()
        occurrence_by_id: dict[str, dict[str, Any]] = {}
        representation_records: list[dict[str, Any]] = []
        witness_rows: list[tuple[Any, ...]] = []
        witness_representation_rows: list[tuple[Any, ...]] = []
        redaction_count = 0
        duplicate_occurrence_count = 0
        hapa_relevant = bool(title and re.search(r"\bhapa\b", title, re.IGNORECASE))
        prior_occurrence_rows = self.db.all(
            "SELECT occurrence_id,normalized_digest FROM memory_occurrences WHERE native_conversation_id=?",
            (session_id,),
        )
        prior_occurrence_ids = {row["occurrence_id"] for row in prior_occurrence_rows}
        prior_representation_ids: dict[str, set[str]] = {
            row["occurrence_id"]: set() for row in prior_occurrence_rows
        }
        for row in self.db.all(
            """SELECT r.occurrence_id,r.representation_id
               FROM memory_occurrence_representations r
               JOIN memory_occurrences o ON o.occurrence_id=r.occurrence_id
               WHERE o.native_conversation_id=?""",
            (session_id,),
        ):
            prior_representation_ids.setdefault(row["occurrence_id"], set()).add(row["representation_id"])
        for line_number, item in enumerate(parsed, start=1):
            ordinal = item.get("ordinal")
            source_order = ordinal if isinstance(ordinal, int) and ordinal >= 0 else line_number - 1
            payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
            native_event_id = _native_event_id(item, source_order)
            role, event_type, normalized, parent = _normalized_codex_payload(item)
            normalized, item_redactions = _redact(normalized)
            redaction_count += item_redactions
            attachments = _attachment_references(payload)
            item_hapa = hapa_relevant or bool(re.search(r"\bhapa\b", normalized, re.IGNORECASE))
            timestamp = item.get("timestamp") if isinstance(item.get("timestamp"), str) else None
            identity = {
                "provider": "codex",
                "nativeConversationId": session_id,
                "nativeEventId": native_event_id,
            }
            occurrence_id = f"occurrence-{_digest(identity)[:24]}"
            normalized_digest = _digest_bytes(normalized.encode("utf-8"))
            representation_identity = {
                **identity,
                "version": PARSER_VERSION,
                "role": role,
                "eventType": event_type,
                "parentNativeEventId": parent,
                "sourceTime": timestamp,
                "normalizedDigest": normalized_digest,
                "attachmentDigest": _digest(attachments),
            }
            representation_id = f"representation-{_digest(representation_identity)[:24]}"
            representation = {
                "representationId": representation_id,
                "transformationVersion": PARSER_VERSION,
                "selectorUnits": "unicode-code-points",
                "text": normalized,
                "textDigest": normalized_digest,
                "credentialRedactions": item_redactions,
                "attachmentReferences": attachments,
            }
            record = {
                "schemaVersion": OCCURRENCE_VERSION,
                "occurrenceId": occurrence_id,
                "provider": "codex",
                "nativeConversationId": session_id,
                "nativeEventId": native_event_id,
                "sourceOrder": source_order,
                "sourceTime": timestamp,
                "ingestedAt": created_at,
                "role": role,
                "eventType": event_type,
                "parentNativeEventId": parent,
                "realm": realm,
                "artifactKind": "occurrence",
                "status": "recorded",
                "authorityScope": authority_scope,
                "world": None,
                "timeline": None,
                "branch": None,
                "knowledgeScope": "source-record",
                "representation": representation,
                "hapaRelevance": "included" if item_hapa else "unreviewed",
            }
            record["recordDigest"] = _digest(record)
            if occurrence_id in occurrence_by_id:
                duplicate_occurrence_count += 1
            else:
                occurrence_by_id[occurrence_id] = record
            representation_record = {
                "schemaVersion": "hapa.occurrence-representation.v1",
                "occurrenceId": occurrence_id,
                "nativeEventId": native_event_id,
                "role": role,
                "eventType": event_type,
                "parentNativeEventId": parent,
                "sourceTime": timestamp,
                **representation,
                "createdAt": created_at,
            }
            representation_record["recordDigest"] = _digest(representation_record)
            representation_records.append(representation_record)
            raw_line = lines[line_number - 1]
            witness_id = f"witness-{_digest({'importId': import_id, 'line': line_number})[:24]}"
            witness_rows.append((
                witness_id,
                import_id,
                occurrence_id,
                line_number,
                _digest_bytes(raw_line),
                created_at,
            ))
            witness_representation_rows.append((witness_id, representation_id, created_at))

        occurrence_records = list(occurrence_by_id.values())
        current_occurrence_ids = set(occurrence_by_id)
        late_added_ids = current_occurrence_ids - prior_occurrence_ids
        deleted_since_prior_ids = prior_occurrence_ids - current_occurrence_ids
        changed_representation_count = sum(
            1 for representation in representation_records
            if representation["occurrenceId"] in prior_occurrence_ids
            and prior_representation_ids.get(representation["occurrenceId"])
            and representation["representationId"] not in prior_representation_ids[representation["occurrenceId"]]
        )
        repeated_prior_witness_count = sum(
            1 for representation in representation_records
            if representation["occurrenceId"] in prior_occurrence_ids
        )
        attachment_availability: dict[str, int] = {}
        for representation in representation_records:
            for attachment in representation["attachmentReferences"]:
                availability = attachment["availability"]
                attachment_availability[availability] = attachment_availability.get(availability, 0) + 1

        coverage = {
            "schemaVersion": "hapa.import-coverage.v1",
            "provider": "codex",
            "nativeConversationId": session_id,
            "title": title,
            "sourceCount": len(lines),
            "occurrenceCount": len(occurrence_records),
            "witnessCount": len(witness_rows),
            "duplicateOccurrenceCount": duplicate_occurrence_count,
            "priorOccurrenceCount": len(prior_occurrence_ids),
            "lateAddedOccurrenceCount": len(late_added_ids),
            "repeatedPriorWitnessCount": repeated_prior_witness_count,
            "changedRepresentationCount": changed_representation_count,
            "deletedSincePriorCount": len(deleted_since_prior_ids),
            "deletedSincePriorNativeEventIds": sorted(
                occurrence_by_id_value["nativeEventId"]
                for occurrence_id in sorted(deleted_since_prior_ids)
                if (occurrence_by_id_value := self.occurrence(occurrence_id))
            )[:100],
            "credentialRedactionCount": redaction_count,
            "ambiguousOrderCount": sum(1 for record in occurrence_records if record["sourceTime"] is None),
            "missingRanges": ([{
                "kind": "events-present-in-prior-import-but-absent-now",
                "count": len(deleted_since_prior_ids),
                "truncated": len(deleted_since_prior_ids) > 100,
            }] if deleted_since_prior_ids else []),
            "unresolvedArtifacts": ([{
                "kind": "attachment-reference-not-opened",
                "count": sum(value for key,value in attachment_availability.items() if key != "embedded-in-raw-source"),
            }] if any(key != "embedded-in-raw-source" for key in attachment_availability) else []),
            "attachmentAvailability": dict(sorted(attachment_availability.items())),
            "completeClaim": False,
            "actualMessageCount": structural_inventory["actualMessageCount"],
            "userMessageCount": structural_inventory["userMessageCount"],
            "humanUserMessageCount": structural_inventory["humanUserMessageCount"],
            "syntheticUserMessageCount": structural_inventory["syntheticUserMessageCount"],
            "assistantMessageCount": structural_inventory["assistantMessageCount"],
            "developerMessageCount": structural_inventory["developerMessageCount"],
            "systemMessageCount": structural_inventory["systemMessageCount"],
            "toolCallCount": structural_inventory["toolCallCount"],
            "toolResultCount": structural_inventory["toolResultCount"],
            "toolCallTypeCounts": structural_inventory["toolCallTypeCounts"],
            "toolResultTypeCounts": structural_inventory["toolResultTypeCounts"],
            "encryptedReasoningCount": structural_inventory["encryptedReasoningCount"],
            "attachmentReferenceCount": structural_inventory["attachmentReferenceCount"],
            "taskStartedCount": structural_inventory["taskStartedCount"],
            "taskCompleteCount": structural_inventory["taskCompleteCount"],
            "hapaRelevantMessageCount": structural_inventory["hapaRelevantMessageCount"],
            "hapaRelevantUserMessageCount": structural_inventory["hapaRelevantUserMessageCount"],
            "hapaRelevantAssistantMessageCount": structural_inventory["hapaRelevantAssistantMessageCount"],
            "firstSourceTime": structural_inventory["firstSourceTime"],
            "lastSourceTime": structural_inventory["lastSourceTime"],
            "topLevelTypeCounts": structural_inventory["topLevelTypeCounts"],
            "payloadTypeCounts": structural_inventory["payloadTypeCounts"],
            "ordering": {
                "ingestion": "source JSONL line order",
                "causal": "native call/turn identifiers when available",
                "displayProjectionVersion": PARSER_VERSION,
            },
        }
        import_record = {**import_identity, "importId": import_id, "coverage": coverage, "createdAt": created_at}
        import_record["recordDigest"] = _digest(import_record)
        try:
            with self.db.transaction() as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO memory_source_blobs VALUES (?,?,?,?,?)",
                    (blob_digest, "application/x-ndjson", len(raw), raw, created_at),
                )
                connection.execute(
                    "INSERT INTO memory_imports VALUES (?,?,?,?,?,?,?,?)",
                    (
                        import_id,
                        "codex",
                        PARSER_VERSION,
                        blob_digest,
                        session_id,
                        json_dump(import_record),
                        import_record["recordDigest"],
                        created_at,
                    ),
                )
                for record in occurrence_records:
                    connection.execute(
                        """INSERT OR IGNORE INTO memory_occurrences VALUES
                        (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (
                            record["occurrenceId"],
                            record["provider"],
                            record["nativeConversationId"],
                            record["nativeEventId"],
                            record["sourceOrder"],
                            record["sourceTime"],
                            record["role"],
                            record["eventType"],
                            record["parentNativeEventId"],
                            record["representation"]["representationId"],
                            record["representation"]["text"],
                            record["representation"]["textDigest"],
                            json_dump(record),
                            record["recordDigest"],
                            created_at,
                        ),
                    )
                for representation in representation_records:
                    connection.execute(
                        """INSERT OR IGNORE INTO memory_occurrence_representations VALUES
                        (?,?,?,?,?,?,?,?)""",
                        (
                            representation["representationId"],
                            representation["occurrenceId"],
                            representation["transformationVersion"],
                            representation["text"],
                            representation["textDigest"],
                            json_dump(representation),
                            representation["recordDigest"],
                            representation["createdAt"],
                        ),
                    )
                for witness in witness_rows:
                    connection.execute(
                        "INSERT INTO memory_occurrence_witnesses VALUES (?,?,?,?,?,?)",
                        witness,
                    )
                for witness_representation in witness_representation_rows:
                    connection.execute(
                        "INSERT INTO memory_witness_representations VALUES (?,?,?)",
                        witness_representation,
                    )
                self.db.append_event(
                    "memory.imported",
                    "experience-import",
                    import_id,
                    {
                        "provider": "codex",
                        "nativeConversationId": session_id,
                        "blobDigest": blob_digest,
                        "occurrenceCount": len(occurrence_records),
                        "witnessCount": len(witness_rows),
                        "recordDigest": import_record["recordDigest"],
                    },
                    actor_id="system:memory-importer",
                    correlation_id=session_id,
                    connection=connection,
                )
        except sqlite3.IntegrityError as error:
            raise MemoryIntegrityError("memory_import_conflict", "import identity conflicts with stored history") from error
        return {**import_record, "idempotentReplay": False}

    def coverage(self, import_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT record_json FROM memory_imports WHERE import_id=?", (import_id,))
        if row is None:
            raise MemoryIntegrityError("memory_import_unknown", "import was not found", status=404)
        return json_load(row["record_json"], {})["coverage"]

    def occurrence(self, occurrence_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT record_json FROM memory_occurrences WHERE occurrence_id=?", (occurrence_id,))
        if row is None:
            raise MemoryIntegrityError("memory_occurrence_unknown", "occurrence was not found", status=404)
        return json_load(row["record_json"], {})

    def representations(self, occurrence_id: str) -> dict[str, Any]:
        self.occurrence(occurrence_id)
        rows = self.db.all(
            """SELECT record_json FROM memory_occurrence_representations
               WHERE occurrence_id=? ORDER BY created_at,representation_id""",
            (occurrence_id,),
        )
        return {
            "schemaVersion": "hapa.occurrence-representation-list.v1",
            "occurrenceId": occurrence_id,
            "count": len(rows),
            "items": [json_load(row["record_json"], {}) for row in rows],
        }

    def occurrences(self, native_conversation_id: str, *, offset: int = 0, limit: int = 100) -> dict[str, Any]:
        checked_limit = max(1, min(int(limit), 500))
        checked_offset = max(0, int(offset))
        rows = self.db.all(
            """SELECT record_json FROM memory_occurrences
               WHERE native_conversation_id=? ORDER BY source_order,occurrence_id LIMIT ? OFFSET ?""",
            (native_conversation_id, checked_limit, checked_offset),
        )
        total = self.db.one(
            "SELECT count(*) AS n FROM memory_occurrences WHERE native_conversation_id=?",
            (native_conversation_id,),
        )
        return {
            "schemaVersion": "hapa.experience-occurrence-list.v1",
            "nativeConversationId": native_conversation_id,
            "offset": checked_offset,
            "limit": checked_limit,
            "total": total["n"] if total else 0,
            "items": [json_load(row["record_json"], {}) for row in rows],
        }

    def import_occurrences(self, import_id: str, *, offset: int = 0, limit: int = 100) -> dict[str, Any]:
        """Return the exact witness sequence and representation captured by one import."""
        row = self.db.one(
            "SELECT native_conversation_id FROM memory_imports WHERE import_id=?",
            (import_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_import_unknown", "import was not found", status=404)
        checked_limit = max(1, min(int(limit), 500))
        checked_offset = max(0, int(offset))
        rows = self.db.all(
            """SELECT w.witness_id,w.source_line,w.raw_line_digest,
                      o.record_json AS occurrence_json,
                      r.record_json AS representation_json
               FROM memory_occurrence_witnesses w
               JOIN memory_occurrences o ON o.occurrence_id=w.occurrence_id
               LEFT JOIN memory_witness_representations wr ON wr.witness_id=w.witness_id
               LEFT JOIN memory_occurrence_representations r
                 ON r.representation_id=wr.representation_id
               WHERE w.import_id=?
               ORDER BY w.source_line,w.witness_id LIMIT ? OFFSET ?""",
            (import_id, checked_limit, checked_offset),
        )
        total = self.db.one(
            "SELECT count(*) AS n FROM memory_occurrence_witnesses WHERE import_id=?",
            (import_id,),
        )
        items = []
        exact_representation_count = 0
        for item in rows:
            occurrence = json_load(item["occurrence_json"], {})
            representation = json_load(item["representation_json"], None)
            if representation is not None:
                exact_representation_count += 1
                occurrence["representation"] = {
                    key: representation[key]
                    for key in (
                        "representationId",
                        "transformationVersion",
                        "selectorUnits",
                        "text",
                        "textDigest",
                        "credentialRedactions",
                        "attachmentReferences",
                    )
                }
            occurrence["witness"] = {
                "witnessId": item["witness_id"],
                "sourceLine": item["source_line"],
                "rawLineDigest": item["raw_line_digest"],
                "representationBinding": (
                    "witness-bound" if representation is not None else "legacy-occurrence-record"
                ),
                "representationRecordDigest": (
                    representation["recordDigest"] if representation is not None else None
                ),
            }
            items.append(occurrence)
        return {
            "schemaVersion": "hapa.import-occurrence-list.v1",
            "importId": import_id,
            "nativeConversationId": row["native_conversation_id"],
            "offset": checked_offset,
            "limit": checked_limit,
            "total": total["n"] if total else 0,
            "exactRepresentationCount": exact_representation_count,
            "legacyFallbackCount": len(items) - exact_representation_count,
            "items": items,
        }

    def query(self, query: str, *, limit: int = 20) -> dict[str, Any]:
        checked = _text(query, "query", 500).strip()
        rows = self.db.all(
            """SELECT occurrence_id,role,event_type,source_time,normalized_text,record_digest
               FROM memory_occurrences WHERE normalized_text LIKE ?
               ORDER BY source_time,source_order,occurrence_id LIMIT ?""",
            (f"%{checked}%", max(1, min(int(limit), 100))),
        )
        return {
            "schemaVersion": "hapa.memory-query-result.v1",
            "query": checked,
            "items": [
                {
                    "occurrenceId": row["occurrence_id"],
                    "role": row["role"],
                    "eventType": row["event_type"],
                    "sourceTime": row["source_time"],
                    "text": row["normalized_text"],
                    "recordDigest": row["record_digest"],
                }
                for row in rows
            ],
        }

    def _representation(self, occurrence_id: str, representation_id: str | None) -> tuple[dict[str, Any], bool]:
        rows = self.db.all(
            """SELECT r.record_json,MAX(w.rowid) AS last_witness_rowid
               FROM memory_occurrence_representations r
               JOIN memory_witness_representations wr ON wr.representation_id=r.representation_id
               JOIN memory_occurrence_witnesses w ON w.witness_id=wr.witness_id
               WHERE r.occurrence_id=?
               GROUP BY r.representation_id
               ORDER BY last_witness_rowid DESC""",
            (occurrence_id,),
        )
        if not rows:
            raise MemoryIntegrityError(
                "evidence_representation_unknown",
                "occurrence has no available representation",
                status=404,
            )
        records = [json_load(row["record_json"], {}) for row in rows]
        if representation_id is None:
            return records[0], True
        for index, record in enumerate(records):
            if record["representationId"] == representation_id:
                return record, index == 0
        raise MemoryIntegrityError(
            "evidence_representation_unknown",
            "representation does not belong to the selected occurrence",
            status=404,
        )

    def _validated_selector(
        self,
        value: Any,
        path: str,
        *,
        actor_id: str,
        realm: str,
        timeline: str | None,
        permitted_access_scopes: list[str],
    ) -> dict[str, Any]:
        selector = _closed(
            value,
            path,
            {"occurrenceId"},
            {
                "selectorType", "representationId", "sourceRevisionDigest", "revisionMode",
                "start", "end", "quote", "jsonPointer", "expectedValue", "realm", "timeline",
                "accessScope",
            },
        )
        occurrence = self.occurrence(_text(selector["occurrenceId"], f"{path}.occurrenceId", 200))
        if occurrence["realm"] != realm or ("realm" in selector and selector["realm"] != occurrence["realm"]):
            raise MemoryIntegrityError(
                "evidence_cross_realm",
                f"{path} belongs to realm {occurrence['realm']!r}, not {realm!r}",
                status=403,
            )
        selected_timeline = selector.get("timeline", timeline)
        if selected_timeline != occurrence["timeline"]:
            raise MemoryIntegrityError(
                "evidence_cross_timeline",
                f"{path} belongs to timeline {occurrence['timeline']!r}, not {selected_timeline!r}",
                status=403,
            )
        access_scope = _text(selector.get("accessScope", "local-private"), f"{path}.accessScope", 200)
        if access_scope not in permitted_access_scopes or access_scope != "local-private":
            raise MemoryIntegrityError(
                "evidence_inaccessible",
                f"{path} requires the local-private access scope",
                status=403,
            )
        representation_id = selector.get("representationId")
        if representation_id is not None:
            representation_id = _text(representation_id, f"{path}.representationId", 200)
        representation, is_current = self._representation(occurrence["occurrenceId"], representation_id)
        revision_mode = selector.get("revisionMode", "current")
        if revision_mode not in {"current", "historical"}:
            raise MemoryIntegrityError("evidence_selector_invalid", f"{path}.revisionMode is unsupported", status=400)
        if not is_current and revision_mode != "historical":
            raise MemoryIntegrityError(
                "evidence_stale",
                f"{path} selects a historical representation without revisionMode=historical",
                status=409,
            )
        expected_revision = selector.get("sourceRevisionDigest")
        if expected_revision is not None and expected_revision != representation["recordDigest"]:
            raise MemoryIntegrityError(
                "evidence_stale",
                f"{path}.sourceRevisionDigest does not match the selected representation",
                status=409,
            )
        selector_type = selector.get("selectorType", "text")
        sealed = {
            "owner": "hapa-wisdom-studio-memory",
            "nativeObjectId": occurrence["nativeEventId"],
            "occurrenceId": occurrence["occurrenceId"],
            "occurrenceRevisionDigest": occurrence["recordDigest"],
            "sourceRevisionDigest": representation["recordDigest"],
            "representationId": representation["representationId"],
            "transformationVersion": representation["transformationVersion"],
            "revisionMode": revision_mode,
            "isCurrentRepresentation": is_current,
            "sealedByActorId": actor_id,
            "speaker": occurrence["role"],
            "occurrenceTime": occurrence["sourceTime"],
            "realm": occurrence["realm"],
            "timeline": occurrence["timeline"],
            "availability": "redacted-derived-representation",
            "accessPolicy": "local-private",
            "accessScope": access_scope,
            "validationResult": "exact",
        }
        if selector_type == "text":
            required = {"start", "end", "quote"}
            if not required <= set(selector) or {"jsonPointer", "expectedValue"} & set(selector):
                raise MemoryIntegrityError("evidence_selector_invalid", f"{path} is not a closed text selector", status=400)
            start, end = selector["start"], selector["end"]
            if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
                raise MemoryIntegrityError("evidence_selector_invalid", f"{path} offsets must be integers", status=400)
            text_value = representation["text"]
            quote = _text(selector["quote"], f"{path}.quote", 20_000, allow_empty=True)
            if start < 0 or end < start or end > len(text_value) or text_value[start:end] != quote:
                raise MemoryIntegrityError("evidence_fabricated", f"{path} text does not resolve exactly", status=400)
            return {
                **sealed,
                "selectorType": "TextPositionSelector+TextQuoteSelector",
                "units": "unicode-code-points",
                "start": start,
                "end": end,
                "quote": quote,
                "quoteDigest": _digest_bytes(quote.encode("utf-8")),
            }
        if selector_type == "data":
            if "jsonPointer" not in selector or "expectedValue" not in selector or {"start", "end", "quote"} & set(selector):
                raise MemoryIntegrityError("evidence_selector_invalid", f"{path} is not a closed data selector", status=400)
            pointer = _text(selector["jsonPointer"], f"{path}.jsonPointer", 2000, allow_empty=True)
            try:
                document = json.loads(representation["text"])
            except json.JSONDecodeError as error:
                raise MemoryIntegrityError(
                    "evidence_selector_invalid",
                    f"{path} selects data from a non-JSON representation",
                    status=400,
                ) from error
            expected_value = _json_data(selector["expectedValue"], f"{path}.expectedValue")
            actual = _json_pointer(document, pointer, f"{path}.jsonPointer")
            if actual != expected_value or type(actual) is not type(expected_value):
                raise MemoryIntegrityError("evidence_fabricated", f"{path}.expectedValue does not match", status=400)
            return {
                **sealed,
                "selectorType": "DataPositionSelector",
                "units": "rfc6901-json-pointer",
                "jsonPointer": pointer,
                "valueType": type(actual).__name__,
                "valueDigest": _digest(actual),
            }
        raise MemoryIntegrityError("evidence_selector_invalid", f"{path}.selectorType is unsupported", status=400)

    def create_capsule(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {"purpose", "evidence", "counterevidence", "realm", "authorityScope", "accessPolicy"},
            {"actorId", "timeline", "accessScope", "permittedAccessScopes"},
        )
        realm = value["realm"]
        if realm not in REALMS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.realm is unsupported", status=400)
        evidence_input = value["evidence"]
        counter_input = value["counterevidence"]
        if not isinstance(evidence_input, list) or not evidence_input:
            raise MemoryIntegrityError("memory_contract_invalid", "request.evidence must be non-empty", status=400)
        if not isinstance(counter_input, list):
            raise MemoryIntegrityError("memory_contract_invalid", "request.counterevidence must be an array", status=400)
        actor_id = _text(value.get("actorId", "system:evidence-sealer"), "request.actorId", 500)
        timeline = value.get("timeline")
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        access_scope = _text(value.get("accessScope", value["accessPolicy"]), "request.accessScope", 200)
        permitted_access_scopes = _text_list(
            value.get("permittedAccessScopes", [access_scope]),
            "request.permittedAccessScopes",
            200,
        )
        if access_scope not in permitted_access_scopes:
            raise MemoryIntegrityError("evidence_inaccessible", "request.accessScope is not permitted", status=403)
        selector_context = {
            "actor_id": actor_id,
            "realm": realm,
            "timeline": timeline,
            "permitted_access_scopes": permitted_access_scopes,
        }
        evidence = [self._validated_selector(item, f"request.evidence[{index}]", **selector_context) for index, item in enumerate(evidence_input)]
        counter = [self._validated_selector(item, f"request.counterevidence[{index}]", **selector_context) for index, item in enumerate(counter_input)]
        snapshot = sorted({item["sourceRevisionDigest"] for item in evidence + counter})
        identity = {
            "schemaVersion": CAPSULE_VERSION,
            "purpose": _text(value["purpose"], "request.purpose", 1000),
            "inputSnapshotDigest": _digest(snapshot),
            "evidence": evidence,
            "counterevidence": counter,
            "sealedByActorId": actor_id,
            "realm": realm,
            "timeline": timeline,
            "authorityScope": _text(value["authorityScope"], "request.authorityScope", 500),
            "accessScope": access_scope,
            "accessPolicy": _text(value["accessPolicy"], "request.accessPolicy", 200),
        }
        capsule_id = f"evidence-capsule-{_digest(identity)[:24]}"
        record = {**identity, "capsuleId": capsule_id, "status": "code-validated", "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT record_json FROM memory_evidence_capsules WHERE capsule_id=?", (capsule_id,)
            ).fetchone()
            if prior:
                stored = json_load(prior[0], {})
                return {**stored, "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_evidence_capsules VALUES (?,?,?,?)",
                (capsule_id, json_dump(record), record["recordDigest"], record["createdAt"]),
            )
            self.db.append_event(
                "memory.evidence-capsule-created",
                "evidence-capsule",
                capsule_id,
                {"recordDigest": record["recordDigest"], "evidenceCount": len(evidence), "counterevidenceCount": len(counter)},
                actor_id=actor_id,
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def _capsule(self, capsule_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_evidence_capsules WHERE capsule_id=?",
            (capsule_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_evidence_unknown", "evidence capsule was not found", status=404)
        return json_load(row["record_json"], {})

    def assertion_reconciliation(self, reconciliation_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_assertion_reconciliations WHERE reconciliation_id=?",
            (reconciliation_id,),
        )
        if row is None:
            raise MemoryIntegrityError(
                "memory_reconciliation_unknown",
                "assertion reconciliation was not found",
                status=404,
            )
        return json_load(row["record_json"], {})

    def reconcile_assertions(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {"actorId", "purpose", "realm", "timeline", "accessScope", "assertions", "relations"},
        )
        actor_id = _text(value["actorId"], "request.actorId", 500)
        purpose = _text(value["purpose"], "request.purpose", 2000)
        realm = value["realm"]
        if realm not in REALMS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.realm is unsupported", status=400)
        timeline = value["timeline"]
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        access_scope = _text(value["accessScope"], "request.accessScope", 200)
        assertion_input = value["assertions"]
        relation_input = value["relations"]
        if not isinstance(assertion_input, list) or not assertion_input:
            raise MemoryIntegrityError("memory_contract_invalid", "request.assertions must be non-empty", status=400)
        if not isinstance(relation_input, list):
            raise MemoryIntegrityError("memory_contract_invalid", "request.relations must be an array", status=400)

        assertions: list[dict[str, Any]] = []
        local_ids: set[str] = set()
        for index, raw in enumerate(assertion_input):
            path = f"request.assertions[{index}]"
            assertion = _closed(
                raw,
                path,
                {
                    "localId", "kind", "subject", "content", "value", "holderActorId",
                    "knowledgeCutoff", "evidenceCapsuleIds", "boundedSearchScope", "confidence",
                },
            )
            local_id = _text(assertion["localId"], f"{path}.localId", 200)
            if local_id in local_ids:
                raise MemoryIntegrityError("memory_contract_invalid", "assertion localId values must be unique", status=400)
            local_ids.add(local_id)
            kind = assertion["kind"]
            if kind not in ASSERTION_KINDS:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.kind is unsupported", status=400)
            evidence_ids = _text_list(assertion["evidenceCapsuleIds"], f"{path}.evidenceCapsuleIds", 200)
            capsules = [self._capsule(identifier) for identifier in evidence_ids]
            for capsule in capsules:
                if capsule["realm"] != realm:
                    raise MemoryIntegrityError("evidence_cross_realm", f"{path} cites a capsule from another realm", status=403)
                if capsule.get("timeline") != timeline:
                    raise MemoryIntegrityError("evidence_cross_timeline", f"{path} cites a capsule from another timeline", status=403)
                if capsule.get("accessScope", capsule["accessPolicy"]) != access_scope:
                    raise MemoryIntegrityError("evidence_inaccessible", f"{path} cites a capsule outside its access scope", status=403)
            if kind in {"claim", "belief", "hypothesis", "absence"} and not evidence_ids:
                raise MemoryIntegrityError(
                    "assertion_evidence_required",
                    f"{path} requires at least one exact Evidence Capsule",
                    status=400,
                )
            holder = assertion["holderActorId"]
            cutoff = assertion["knowledgeCutoff"]
            bounded = assertion["boundedSearchScope"]
            confidence = assertion["confidence"]
            if holder is not None:
                holder = _text(holder, f"{path}.holderActorId", 500)
            if cutoff is not None:
                cutoff = _text(cutoff, f"{path}.knowledgeCutoff", 500)
            if confidence is not None and (
                isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1
            ):
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.confidence must be within 0..1", status=400)
            if kind == "belief" and (holder is None or cutoff is None):
                raise MemoryIntegrityError(
                    "assertion_belief_unbound",
                    f"{path} belief requires holderActorId and knowledgeCutoff",
                    status=400,
                )
            if kind != "belief" and holder is not None:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.holderActorId is belief-only", status=400)
            if kind in {"unknown", "absence"} and assertion["value"] is not None:
                raise MemoryIntegrityError(
                    "memory_contract_invalid",
                    f"{path}.value must be null for {kind}",
                    status=400,
                )
            checked_scope = None
            if kind == "absence":
                if not isinstance(bounded, dict):
                    raise MemoryIntegrityError(
                        "assertion_absence_unbounded",
                        f"{path} absence requires a boundedSearchScope",
                        status=400,
                    )
                checked_scope = _closed(
                    bounded,
                    f"{path}.boundedSearchScope",
                    {"query", "corpusRef", "coverageStatement", "complete", "universalClaim"},
                )
                for key in ("query", "corpusRef", "coverageStatement"):
                    checked_scope[key] = _text(checked_scope[key], f"{path}.boundedSearchScope.{key}", 2000)
                if not isinstance(checked_scope["complete"], bool) or checked_scope["universalClaim"] is not False:
                    raise MemoryIntegrityError(
                        "assertion_absence_unbounded",
                        f"{path} absence must declare bounded completeness and universalClaim=false",
                        status=400,
                    )
            elif bounded is not None:
                raise MemoryIntegrityError(
                    "memory_contract_invalid",
                    f"{path}.boundedSearchScope is absence-only",
                    status=400,
                )
            normalized = {
                "localId": local_id,
                "kind": kind,
                "subject": _text(assertion["subject"], f"{path}.subject", 5000),
                "content": _text(assertion["content"], f"{path}.content", 10_000),
                "value": _json_data(assertion["value"], f"{path}.value"),
                "holderActorId": holder,
                "knowledgeCutoff": cutoff,
                "evidenceCapsuleIds": evidence_ids,
                "boundedSearchScope": checked_scope,
                "confidence": confidence,
                "realm": realm,
                "timeline": timeline,
                "accessScope": access_scope,
                "status": "candidate-not-canon",
            }
            normalized["assertionId"] = f"memory-assertion-{_digest(normalized)[:24]}"
            assertions.append(normalized)

        relations: list[dict[str, Any]] = []
        relation_local_ids: set[str] = set()
        for index, raw in enumerate(relation_input):
            path = f"request.relations[{index}]"
            relation = _closed(
                raw,
                path,
                {"localId", "type", "sourceLocalId", "targetLocalId", "rationale", "evidenceCapsuleIds"},
            )
            local_id = _text(relation["localId"], f"{path}.localId", 200)
            if local_id in relation_local_ids:
                raise MemoryIntegrityError("memory_contract_invalid", "relation localId values must be unique", status=400)
            relation_local_ids.add(local_id)
            relation_type = relation["type"]
            if relation_type not in ASSERTION_RELATIONS:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.type is unsupported", status=400)
            source = _text(relation["sourceLocalId"], f"{path}.sourceLocalId", 200)
            target = _text(relation["targetLocalId"], f"{path}.targetLocalId", 200)
            if source == target or source not in local_ids or target not in local_ids:
                raise MemoryIntegrityError(
                    "assertion_relation_invalid",
                    f"{path} must link two distinct assertions in this reconciliation",
                    status=400,
                )
            evidence_ids = _text_list(relation["evidenceCapsuleIds"], f"{path}.evidenceCapsuleIds", 200)
            for capsule_id in evidence_ids:
                capsule = self._capsule(capsule_id)
                if capsule["realm"] != realm:
                    raise MemoryIntegrityError("evidence_cross_realm", f"{path} cites a capsule from another realm", status=403)
                if capsule.get("timeline") != timeline:
                    raise MemoryIntegrityError("evidence_cross_timeline", f"{path} cites a capsule from another timeline", status=403)
                if capsule.get("accessScope", capsule["accessPolicy"]) != access_scope:
                    raise MemoryIntegrityError("evidence_inaccessible", f"{path} cites a capsule outside its access scope", status=403)
            normalized = {
                "localId": local_id,
                "type": relation_type,
                "sourceLocalId": source,
                "targetLocalId": target,
                "rationale": _text(relation["rationale"], f"{path}.rationale", 5000),
                "evidenceCapsuleIds": evidence_ids,
            }
            normalized["relationId"] = f"memory-assertion-relation-{_digest(normalized)[:24]}"
            relations.append(normalized)

        identity = {
            "schemaVersion": ASSERTION_RECONCILIATION_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "actorId": actor_id,
            "purpose": purpose,
            "realm": realm,
            "timeline": timeline,
            "accessScope": access_scope,
            "assertions": assertions,
            "relations": relations,
            "authority": {
                "candidateOnly": True,
                "acceptedCanonMutation": False,
                "acceptedManuscriptMutation": False,
                "externalPublication": False,
            },
        }
        reconciliation_id = f"assertion-reconciliation-{_digest(identity)[:24]}"
        record = {
            **identity,
            "reconciliationId": reconciliation_id,
            "status": "candidate-not-canon",
            "createdAt": utc_now(),
        }
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT record_json FROM memory_assertion_reconciliations WHERE reconciliation_id=?",
                (reconciliation_id,),
            ).fetchone()
            if prior:
                return {**json_load(prior[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_assertion_reconciliations VALUES (?,?,?,?,?)",
                (
                    reconciliation_id,
                    realm,
                    json_dump(record),
                    record["recordDigest"],
                    record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.assertions-reconciled",
                "assertion-reconciliation",
                reconciliation_id,
                {
                    "recordDigest": record["recordDigest"],
                    "assertionCount": len(assertions),
                    "relationCount": len(relations),
                    "kinds": sorted({item["kind"] for item in assertions}),
                },
                actor_id=actor_id,
                correlation_id=reconciliation_id,
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def _artifact(self, artifact_id: str) -> dict[str, Any]:
        row = self.db.one("SELECT record_json FROM memory_artifacts WHERE artifact_id=?", (artifact_id,))
        if row is None:
            raise MemoryIntegrityError("memory_artifact_unknown", "memory artifact was not found", status=404)
        return json_load(row["record_json"], {})

    def append_artifact(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "lens", "sourceOccurrenceIds", "childArtifactIds", "summary", "assertions",
                "unresolvedIssues", "omissionMap", "evidenceCapsuleIds", "operationalStateRefs",
                "provenance", "accessPolicy",
            },
        )
        lens = value["lens"]
        if lens not in LENSES:
            raise MemoryIntegrityError("memory_contract_invalid", "request.lens is unsupported", status=400)
        occurrence_ids = _text_list(value["sourceOccurrenceIds"], "request.sourceOccurrenceIds", 200)
        child_ids = _text_list(value["childArtifactIds"], "request.childArtifactIds", 200)
        if not occurrence_ids and not child_ids:
            raise MemoryIntegrityError("memory_contract_invalid", "an artifact needs source occurrences or child artifacts", status=400)
        occurrences = [self.occurrence(identifier) for identifier in occurrence_ids]
        children = [self._artifact(identifier) for identifier in child_ids]
        if lens in {"episode", "phase", "epoch", "root"} and not (2 <= len(children) <= 8):
            raise MemoryIntegrityError("memory_fan_in_invalid", "recursive summaries require fan-in from 2 through 8", status=400)
        provenance = _closed(
            value["provenance"],
            "request.provenance",
            {"actorId", "providerId", "modelRevision", "executionId", "promptRevision", "generatedAt", "liveExecuted"},
        )
        if not isinstance(provenance["liveExecuted"], bool):
            raise MemoryIntegrityError("memory_contract_invalid", "provenance.liveExecuted must be boolean", status=400)
        for key in ("actorId", "executionId", "promptRevision", "generatedAt"):
            _text(provenance[key], f"request.provenance.{key}", 500)
        if provenance["providerId"] is not None:
            _text(provenance["providerId"], "request.provenance.providerId", 500)
        if provenance["modelRevision"] is not None:
            _text(provenance["modelRevision"], "request.provenance.modelRevision", 500)
        capsule_ids = _text_list(value["evidenceCapsuleIds"], "request.evidenceCapsuleIds", 200)
        for capsule_id in capsule_ids:
            if self.db.one("SELECT 1 AS present FROM memory_evidence_capsules WHERE capsule_id=?", (capsule_id,)) is None:
                raise MemoryIntegrityError("memory_evidence_unknown", "evidence capsule was not found", status=404)
        if lens == "green":
            if {child["lens"] for child in children} != {"red", "blue"} or len(children) != 2:
                raise MemoryIntegrityError("memory_rgb_invalid", "Green requires exactly one Red and one Blue child", status=400)
            if len({child["inputSnapshotDigest"] for child in children}) != 1:
                raise MemoryIntegrityError("memory_rgb_invalid", "Red and Blue must read the same frozen snapshot", status=400)
            if len({child["provenance"]["executionId"] for child in children}) != 2:
                raise MemoryIntegrityError("memory_rgb_invalid", "Red and Blue must have independent executions", status=400)
        assertions_input = value["assertions"]
        if not isinstance(assertions_input, list):
            raise MemoryIntegrityError("memory_contract_invalid", "request.assertions must be an array", status=400)
        assertions = []
        for index, item in enumerate(assertions_input):
            assertion = _closed(
                item,
                f"request.assertions[{index}]",
                {
                    "subject", "content", "assertionType", "speaker", "evidenceStatus", "evidenceRefs",
                    "conflictRefs", "sourceTime", "validityTime", "realm", "timeline", "authorityScope",
                },
            )
            if assertion["evidenceStatus"] not in EVIDENCE_STATUSES:
                raise MemoryIntegrityError("memory_contract_invalid", "assertion evidenceStatus is unsupported", status=400)
            if assertion["realm"] not in REALMS:
                raise MemoryIntegrityError("memory_contract_invalid", "assertion realm is unsupported", status=400)
            assertion["evidenceRefs"] = _text_list(assertion["evidenceRefs"], "assertion.evidenceRefs", 300)
            assertion["conflictRefs"] = _text_list(assertion["conflictRefs"], "assertion.conflictRefs", 300)
            for key in ("subject", "content", "assertionType", "speaker", "authorityScope"):
                assertion[key] = _text(assertion[key], f"assertion.{key}", 5000)
            assertions.append(assertion)
        source_digests = [item["recordDigest"] for item in occurrences]
        child_digests = [item["recordDigest"] for item in children]
        input_snapshot_digest = _digest({"occurrences": source_digests, "children": child_digests})
        identity = {
            "schemaVersion": ARTIFACT_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "lens": lens,
            "inputSnapshotDigest": input_snapshot_digest,
            "sourceOccurrenceIds": occurrence_ids,
            "childArtifactIds": child_ids,
            "summary": _text(value["summary"], "request.summary", 32_000),
            "assertions": assertions,
            "unresolvedIssues": _text_list(value["unresolvedIssues"], "request.unresolvedIssues", 2000),
            "omissionMap": _text_list(value["omissionMap"], "request.omissionMap", 2000),
            "evidenceCapsuleIds": capsule_ids,
            "operationalStateRefs": _text_list(value["operationalStateRefs"], "request.operationalStateRefs", 500),
            "provenance": provenance,
            "accessPolicy": _text(value["accessPolicy"], "request.accessPolicy", 200),
            "status": "candidate",
            "supersession": None,
        }
        artifact_id = f"memory-artifact-{_digest(identity)[:24]}"
        record = {**identity, "artifactId": artifact_id, "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute("SELECT record_json FROM memory_artifacts WHERE artifact_id=?", (artifact_id,)).fetchone()
            if prior:
                return {**json_load(prior[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_artifacts VALUES (?,?,?,?,?,?)",
                (artifact_id, lens, input_snapshot_digest, json_dump(record), record["recordDigest"], record["createdAt"]),
            )
            self.db.append_event(
                "memory.artifact-appended",
                "memory-artifact",
                artifact_id,
                {"lens": lens, "recordDigest": record["recordDigest"], "inputSnapshotDigest": input_snapshot_digest},
                actor_id=provenance["actorId"],
                correlation_id=input_snapshot_digest,
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def artifact(self, artifact_id: str) -> dict[str, Any]:
        return self._artifact(artifact_id)

    def _append_role_receipt(
        self,
        *,
        qualification_run_id: str,
        role_request: Mapping[str, Any],
        provider_id: str,
        model_id: str,
        invocation: Mapping[str, Any] | None = None,
        error_code: str | None = None,
    ) -> dict[str, Any]:
        outcome = "succeeded" if invocation is not None else "failed"
        provenance = dict(invocation.get("executionProvenance", {})) if invocation else {
            "providerId": provider_id,
            "providerVersion": None,
            "adapterId": None,
            "adapterVersion": None,
            "modelId": model_id,
            "modelVersion": None,
            "startedAt": None,
            "completedAt": utc_now(),
            "liveExecuted": False,
        }
        identity = {
            "schemaVersion": MEMORY_ROLE_RECEIPT_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "qualificationRunId": qualification_run_id,
            "executionId": role_request["executionId"],
            "role": role_request["role"],
            "outcome": outcome,
            "inputSnapshotDigest": role_request["inputSnapshotDigest"],
            "providerId": provider_id,
            "modelId": model_id,
            "promptRevision": role_request["promptRevision"],
            "promptDigest": hashlib.sha256(memory_role_model_prompt(role_request).encode("utf-8")).hexdigest(),
            "configurationDigest": invocation.get("configurationDigest") if invocation else None,
            "resultDigest": invocation.get("resultDigest") if invocation else None,
            "result": _copy(invocation.get("result")) if invocation else None,
            "executionProvenance": provenance,
            "errorCode": error_code,
            "authority": {
                "candidateOnly": True,
                "selfCertificationAccepted": False,
                "acceptedCanonMutation": False,
                "acceptedManuscriptMutation": False,
                "externalPublication": False,
            },
        }
        receipt_id = f"memory-role-receipt-{_digest(identity)[:24]}"
        record = {**identity, "receiptId": receipt_id, "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO memory_role_receipts VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    receipt_id,
                    qualification_run_id,
                    role_request["executionId"],
                    role_request["role"],
                    outcome,
                    role_request["inputSnapshotDigest"],
                    json_dump(record),
                    record["recordDigest"],
                    record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.role-execution-receipted",
                "memory-role-receipt",
                receipt_id,
                {
                    "qualificationRunId": qualification_run_id,
                    "role": role_request["role"],
                    "outcome": outcome,
                    "recordDigest": record["recordDigest"],
                },
                actor_id="system:memory-role-receipt-sealer",
                correlation_id=qualification_run_id,
                connection=connection,
            )
        return record

    @staticmethod
    def _artifact_request_from_role(
        *,
        role: str,
        invocation: Mapping[str, Any],
        occurrence_ids: list[str],
        child_ids: list[str],
        capsule_ids: list[str],
        access_scope: str,
    ) -> dict[str, Any]:
        result = invocation["result"]
        provenance = invocation["executionProvenance"]
        return {
            "lens": role,
            "sourceOccurrenceIds": occurrence_ids,
            "childArtifactIds": child_ids,
            "summary": result["summary"],
            "assertions": [],
            "unresolvedIssues": result["unresolvedIssues"],
            "omissionMap": [item["content"] for item in result["dimensions"]["omissions"]],
            "evidenceCapsuleIds": capsule_ids,
            "operationalStateRefs": [],
            "provenance": {
                "actorId": f"model:{role}",
                "providerId": provenance["providerId"],
                "modelRevision": provenance["modelVersion"],
                "executionId": invocation["executionId"],
                "promptRevision": invocation["promptRevision"],
                "generatedAt": provenance["completedAt"],
                "liveExecuted": True,
            },
            "accessPolicy": access_scope,
        }

    def qualify_rgb(self, request: Mapping[str, Any], provider_registry: Any) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "providerId", "modelId", "purpose", "sourceOccurrenceIds", "evidenceCapsuleIds",
                "assertionReconciliationIds", "realm", "timeline", "accessScope", "promptRevision",
            },
        )
        provider_id = _text(value["providerId"], "request.providerId", 200)
        model_id = _text(value["modelId"], "request.modelId", 500)
        purpose = _text(value["purpose"], "request.purpose", 2_000)
        prompt_revision = _text(value["promptRevision"], "request.promptRevision", 200)
        occurrence_ids = _text_list(value["sourceOccurrenceIds"], "request.sourceOccurrenceIds", 200)
        capsule_ids = _text_list(value["evidenceCapsuleIds"], "request.evidenceCapsuleIds", 200)
        reconciliation_ids = _text_list(
            value["assertionReconciliationIds"],
            "request.assertionReconciliationIds",
            200,
        )
        if not occurrence_ids or not capsule_ids:
            raise MemoryIntegrityError(
                "memory_role_snapshot_invalid",
                "RGB qualification requires source occurrences and exact evidence capsules",
                status=400,
            )
        realm = value["realm"]
        if realm not in REALMS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.realm is unsupported", status=400)
        timeline = value["timeline"]
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        access_scope = _text(value["accessScope"], "request.accessScope", 200)
        occurrences = [self.occurrence(identifier) for identifier in occurrence_ids]
        capsules = [self._capsule(identifier) for identifier in capsule_ids]
        reconciliations = [self.assertion_reconciliation(identifier) for identifier in reconciliation_ids]
        for item in [*capsules, *reconciliations]:
            if item.get("realm") != realm:
                raise MemoryIntegrityError("evidence_cross_realm", "RGB input crosses the requested realm", status=409)
            if item.get("timeline") != timeline:
                raise MemoryIntegrityError("evidence_cross_timeline", "RGB input crosses the requested timeline", status=409)
            item_access = item.get("accessScope")
            if item_access != access_scope:
                raise MemoryIntegrityError("evidence_inaccessible", "RGB input crosses the requested access scope", status=403)
        selected_occurrences = set(occurrence_ids)
        capsule_occurrences = {
            selector["occurrenceId"]
            for capsule in capsules
            for selector in [*capsule.get("evidence", []), *capsule.get("counterevidence", [])]
        }
        if not capsule_occurrences <= selected_occurrences:
            raise MemoryIntegrityError(
                "memory_role_snapshot_invalid",
                "Every capsule occurrence must be included in sourceOccurrenceIds",
                status=409,
            )
        snapshot = {
            "schemaVersion": "hapa.memory-role-frozen-snapshot.v1",
            "realm": realm,
            "timeline": timeline,
            "accessScope": access_scope,
            "occurrences": [
                {
                    "occurrenceId": item["occurrenceId"],
                    "recordDigest": item["recordDigest"],
                    "role": item["role"],
                    "eventType": item["eventType"],
                    "sourceTime": item["sourceTime"],
                }
                for item in occurrences
            ],
            "evidenceCapsules": capsules,
            "assertionReconciliations": reconciliations,
        }
        input_snapshot_digest = memory_role_digest_json(snapshot)
        qualification_run_id = new_id("memory-rgb-run")
        invocations: dict[str, dict[str, Any]] = {}
        receipts: dict[str, dict[str, Any]] = {}
        artifacts: dict[str, dict[str, Any]] = {}

        def execute(role: str, peer_results: list[Mapping[str, Any]]) -> dict[str, Any]:
            execution_id = new_id(f"memory-{role}")
            role_request = build_memory_role_request(
                role=role,
                execution_id=execution_id,
                input_snapshot_digest=input_snapshot_digest,
                purpose=purpose,
                snapshot=snapshot,
                peer_results=peer_results,
                prompt_revision=prompt_revision,
            )
            try:
                invocation = provider_registry.invoke_memory_role(
                    provider_id,
                    role_request,
                    model_id=model_id,
                )
            except ProviderRuntimeError as error:
                receipts[role] = self._append_role_receipt(
                    qualification_run_id=qualification_run_id,
                    role_request=role_request,
                    provider_id=provider_id,
                    model_id=model_id,
                    error_code=error.code,
                )
                raise MemoryIntegrityError(
                    "memory_role_unavailable",
                    f"{role.capitalize()} did not complete the closed live provider contract ({error.code})",
                    status=503,
                ) from error
            receipts[role] = self._append_role_receipt(
                qualification_run_id=qualification_run_id,
                role_request=role_request,
                provider_id=provider_id,
                model_id=model_id,
                invocation=invocation,
            )
            invocations[role] = invocation
            return invocation

        red = execute("red", [])
        blue = execute("blue", [])
        peer_results = [
            {
                "role": role,
                "executionId": invocations[role]["executionId"],
                "resultDigest": invocations[role]["resultDigest"],
                "result": invocations[role]["result"],
            }
            for role in ("red", "blue")
        ]
        green = execute("green", peer_results)
        # Candidate artifacts are emitted only after every role has completed;
        # a failed or unavailable Green therefore leaves receipts, not a
        # partially wired RGB artifact graph.
        artifacts["red"] = self.append_artifact(self._artifact_request_from_role(
            role="red", invocation=red, occurrence_ids=occurrence_ids, child_ids=[],
            capsule_ids=capsule_ids, access_scope=access_scope,
        ))
        artifacts["blue"] = self.append_artifact(self._artifact_request_from_role(
            role="blue", invocation=blue, occurrence_ids=occurrence_ids, child_ids=[],
            capsule_ids=capsule_ids, access_scope=access_scope,
        ))
        artifacts["green"] = self.append_artifact(self._artifact_request_from_role(
            role="green", invocation=green, occurrence_ids=[],
            child_ids=[artifacts["red"]["artifactId"], artifacts["blue"]["artifactId"]],
            capsule_ids=capsule_ids, access_scope=access_scope,
        ))
        exact_models = {
            invocation["executionProvenance"]["modelVersion"]
            for invocation in invocations.values()
        }
        exact_providers = {
            (invocation["executionProvenance"]["providerId"], invocation["executionProvenance"]["providerVersion"])
            for invocation in invocations.values()
        }
        trusted_checks = {
            "allRolesLiveExecuted": all(
                invocation["executionProvenance"]["liveExecuted"] is True
                for invocation in invocations.values()
            ),
            "sameFrozenInputSnapshot": len({invocation["inputSnapshotDigest"] for invocation in invocations.values()}) == 1,
            "independentRedBlueExecutions": red["executionId"] != blue["executionId"],
            "greenBindsExactPeers": set(green["result"]["sourceExecutionIds"]) == {red["executionId"], blue["executionId"]},
            "allDimensionsPresent": all(
                all(invocation["result"]["dimensions"].get(dimension) for dimension in MEMORY_ROLE_DIMENSIONS)
                for invocation in invocations.values()
            ),
            "exactProviderVersionBound": len(exact_providers) == 1,
            "exactModelRevisionBound": len(exact_models) == 1,
            "modelSelfCertificationAccepted": False,
        }
        if not all(value is True for key, value in trusted_checks.items() if key != "modelSelfCertificationAccepted"):
            raise MemoryIntegrityError(
                "memory_role_qualification_failed",
                "Trusted RGB qualification checks did not all pass",
                status=409,
            )
        identity = {
            "schemaVersion": MEMORY_ROLE_QUALIFICATION_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "qualificationRunId": qualification_run_id,
            "inputSnapshotDigest": input_snapshot_digest,
            "provider": {
                "providerId": provider_id,
                "providerVersion": next(iter(exact_providers))[1],
                "modelId": model_id,
                "modelRevision": next(iter(exact_models)),
            },
            "promptRevision": prompt_revision,
            "receiptIds": {role: receipts[role]["receiptId"] for role in ("red", "blue", "green")},
            "artifactIds": {role: artifacts[role]["artifactId"] for role in ("red", "blue", "green")},
            "trustedChecks": trusted_checks,
            "authority": {
                "candidateOnly": True,
                "qualifiedBy": "trusted-code:hapa-memory-rgb-v1",
                "selfCertificationAccepted": False,
                "acceptedCanonMutation": False,
                "acceptedManuscriptMutation": False,
                "externalPublication": False,
            },
        }
        qualification_id = f"memory-rgb-qualification-{_digest(identity)[:24]}"
        record = {
            **identity,
            "qualificationId": qualification_id,
            "status": "qualified-for-candidate-memory-role-use",
            "createdAt": utc_now(),
        }
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO memory_role_qualifications VALUES (?,?,?,?,?,?)",
                (
                    qualification_id,
                    qualification_run_id,
                    record["status"],
                    json_dump(record),
                    record["recordDigest"],
                    record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.rgb-qualified",
                "memory-rgb-qualification",
                qualification_id,
                {
                    "recordDigest": record["recordDigest"],
                    "inputSnapshotDigest": input_snapshot_digest,
                    "receiptIds": record["receiptIds"],
                },
                actor_id="trusted-code:hapa-memory-rgb-v1",
                correlation_id=qualification_run_id,
                connection=connection,
            )
        return record

    def role_qualification(self, qualification_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_role_qualifications WHERE qualification_id=?",
            (qualification_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_role_qualification_unknown", "RGB qualification was not found", status=404)
        return json_load(row["record_json"], {})

    def structured_state(self, state_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_structured_states WHERE state_id=?",
            (state_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_structured_state_unknown", "structured perspective state was not found", status=404)
        return json_load(row["record_json"], {})

    def compile_structured_state(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "qualificationId", "assertionReconciliationIds", "agentIdentityId",
                "characterInstanceId", "compilerExecutionId", "realm", "timeline",
                "canonSnapshotRef", "knowledgeCutoff", "authorization", "summary",
                "state", "proposedChanges", "conflicts", "unresolvedIssues", "omissionMap",
            },
        )
        qualification_id = _text(value["qualificationId"], "request.qualificationId", 200)
        qualification = self.role_qualification(qualification_id)
        if qualification.get("status") != "qualified-for-candidate-memory-role-use":
            raise MemoryIntegrityError(
                "memory_role_qualification_invalid",
                "structured state requires a trusted, candidate-memory RGB qualification",
                status=409,
            )
        agent_identity_id = _text(value["agentIdentityId"], "request.agentIdentityId", 500)
        character_instance_id = _text(value["characterInstanceId"], "request.characterInstanceId", 500)
        compiler_execution_id = _text(value["compilerExecutionId"], "request.compilerExecutionId", 500)
        if len({agent_identity_id, character_instance_id, compiler_execution_id}) != 3:
            raise MemoryIntegrityError(
                "memory_identity_scope_invalid",
                "agent identity, character instance, and compiler execution must remain distinct",
                status=400,
            )
        realm = value["realm"]
        if realm not in REALMS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.realm is unsupported", status=400)
        timeline = value["timeline"]
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        canon_snapshot_ref = _text(value["canonSnapshotRef"], "request.canonSnapshotRef", 500)
        knowledge_cutoff = _text(value["knowledgeCutoff"], "request.knowledgeCutoff", 500)
        authorization = _closed(
            value["authorization"],
            "request.authorization",
            {"actorId", "authorizationId", "scope"},
        )
        authorization = {
            "actorId": _text(authorization["actorId"], "request.authorization.actorId", 500),
            "authorizationId": _text(authorization["authorizationId"], "request.authorization.authorizationId", 500),
            "scope": _text(authorization["scope"], "request.authorization.scope", 500),
        }
        if authorization["scope"] != "compile-candidate-structured-state":
            raise MemoryIntegrityError(
                "memory_authorization_invalid",
                "authorization scope must be compile-candidate-structured-state",
                status=403,
            )
        green_artifact = self._artifact(qualification["artifactIds"]["green"])
        if green_artifact["lens"] != "green" or not green_artifact["provenance"]["liveExecuted"]:
            raise MemoryIntegrityError(
                "memory_role_qualification_invalid",
                "qualification does not bind a live Green candidate artifact",
                status=409,
            )
        capsule_ids = set(green_artifact["evidenceCapsuleIds"])
        capsules = {identifier: self._capsule(identifier) for identifier in sorted(capsule_ids)}
        for capsule in capsules.values():
            if capsule.get("realm") != realm:
                raise MemoryIntegrityError("evidence_cross_realm", "structured state crosses its qualified realm", status=409)
            if capsule.get("timeline") != timeline:
                raise MemoryIntegrityError("evidence_cross_timeline", "structured state crosses its qualified timeline", status=409)
        reconciliation_ids = _text_list(
            value["assertionReconciliationIds"],
            "request.assertionReconciliationIds",
            200,
        )
        reconciliations = [self.assertion_reconciliation(identifier) for identifier in reconciliation_ids]
        assertion_ids: set[str] = set()
        for reconciliation in reconciliations:
            if reconciliation.get("realm") != realm or reconciliation.get("timeline") != timeline:
                raise MemoryIntegrityError(
                    "memory_reconciliation_scope_invalid",
                    "structured state assertion reconciliation crosses realm or timeline",
                    status=409,
                )
            for assertion in reconciliation["assertions"]:
                if not set(assertion["evidenceCapsuleIds"]) <= capsule_ids:
                    raise MemoryIntegrityError(
                        "memory_reconciliation_scope_invalid",
                        "structured state assertion cites evidence outside the qualified snapshot",
                        status=409,
                    )
                assertion_ids.add(assertion["assertionId"])

        state_input = _closed(value["state"], "request.state", set(STRUCTURED_STATE_KINDS))
        state: dict[str, list[dict[str, Any]]] = {}
        all_local_ids: set[str] = set()
        pending_conflict_refs: list[tuple[str, list[str]]] = []
        for kind in STRUCTURED_STATE_KINDS:
            raw_entries = state_input[kind]
            if not isinstance(raw_entries, list) or len(raw_entries) > 10_000:
                raise MemoryIntegrityError(
                    "memory_contract_invalid",
                    f"request.state.{kind} must be an array of at most 10000 entries",
                    status=400,
                )
            entries = []
            for index, raw_entry in enumerate(raw_entries):
                path = f"request.state.{kind}[{index}]"
                entry = _closed(
                    raw_entry,
                    path,
                    {
                        "localId", "subject", "predicate", "value", "status", "knowledgeStatus",
                        "truthStatus", "ownerActorId", "evidenceCapsuleIds", "assertionIds",
                        "conflictRefs", "sourceTime", "validityTime", "transitionAuthorityRef",
                    },
                )
                local_id = _text(entry["localId"], f"{path}.localId", 500)
                if local_id in all_local_ids:
                    raise MemoryIntegrityError("memory_contract_invalid", "structured state local IDs must be unique", status=400)
                all_local_ids.add(local_id)
                status = entry["status"]
                if status not in STRUCTURED_STATE_STATUSES[kind]:
                    raise MemoryIntegrityError(
                        "memory_state_transition_invalid",
                        f"{path}.status is unsupported for {kind}",
                        status=400,
                    )
                knowledge_status = entry["knowledgeStatus"]
                if knowledge_status not in STRUCTURED_KNOWLEDGE_STATUSES:
                    raise MemoryIntegrityError("memory_contract_invalid", f"{path}.knowledgeStatus is unsupported", status=400)
                truth_status = entry["truthStatus"]
                if truth_status not in STRUCTURED_TRUTH_STATUSES:
                    raise MemoryIntegrityError("memory_contract_invalid", f"{path}.truthStatus is unsupported", status=400)
                transition_authority_ref = entry["transitionAuthorityRef"]
                if transition_authority_ref is not None:
                    transition_authority_ref = _text(
                        transition_authority_ref,
                        f"{path}.transitionAuthorityRef",
                        500,
                    )
                if status in STRUCTURED_TRANSITION_BOUND_STATUSES[kind] and transition_authority_ref is None:
                    raise MemoryIntegrityError(
                        "memory_state_transition_invalid",
                        f"{path}.status requires an explicit transitionAuthorityRef",
                        status=409,
                    )
                evidence_refs = _text_list(entry["evidenceCapsuleIds"], f"{path}.evidenceCapsuleIds", 200)
                if not evidence_refs or not set(evidence_refs) <= capsule_ids:
                    raise MemoryIntegrityError(
                        "memory_state_evidence_invalid",
                        f"{path} must cite evidence from the qualified frozen snapshot",
                        status=409,
                    )
                assertion_refs = _text_list(entry["assertionIds"], f"{path}.assertionIds", 200)
                if not set(assertion_refs) <= assertion_ids:
                    raise MemoryIntegrityError(
                        "memory_state_evidence_invalid",
                        f"{path} cites an unknown typed assertion",
                        status=409,
                    )
                conflict_refs = _text_list(entry["conflictRefs"], f"{path}.conflictRefs", 500)
                pending_conflict_refs.append((path, conflict_refs))
                owner_actor_id = entry["ownerActorId"]
                if owner_actor_id is not None:
                    owner_actor_id = _text(owner_actor_id, f"{path}.ownerActorId", 500)
                source_time = entry["sourceTime"]
                if source_time is not None:
                    source_time = _text(source_time, f"{path}.sourceTime", 500)
                validity_time = entry["validityTime"]
                if validity_time is not None:
                    validity_time = _text(validity_time, f"{path}.validityTime", 500)
                normalized = {
                    "localId": local_id,
                    "category": kind,
                    "subject": _text(entry["subject"], f"{path}.subject", 2_000),
                    "predicate": _text(entry["predicate"], f"{path}.predicate", 2_000),
                    "value": _json_data(entry["value"], f"{path}.value"),
                    "status": status,
                    "knowledgeStatus": knowledge_status,
                    "truthStatus": truth_status,
                    "transitionAuthorityRef": transition_authority_ref,
                    "ownerActorId": owner_actor_id,
                    "evidenceCapsuleIds": evidence_refs,
                    "assertionIds": assertion_refs,
                    "conflictRefs": conflict_refs,
                    "sourceTime": source_time,
                    "validityTime": validity_time,
                }
                normalized["entryId"] = f"memory-state-entry-{_digest(normalized)[:24]}"
                entries.append(normalized)
            state[kind] = entries

        proposed_changes_input = value["proposedChanges"]
        if not isinstance(proposed_changes_input, list) or len(proposed_changes_input) > 10_000:
            raise MemoryIntegrityError("memory_contract_invalid", "request.proposedChanges must be a bounded array", status=400)
        proposed_changes = []
        proposal_local_ids: set[str] = set()
        for index, raw_proposal in enumerate(proposed_changes_input):
            path = f"request.proposedChanges[{index}]"
            proposal = _closed(
                raw_proposal,
                path,
                {"localId", "operation", "category", "targetLocalId", "proposedStatus", "rationale", "evidenceCapsuleIds"},
            )
            local_id = _text(proposal["localId"], f"{path}.localId", 500)
            if local_id in all_local_ids or local_id in proposal_local_ids:
                raise MemoryIntegrityError("memory_contract_invalid", "proposal local IDs must be unique", status=400)
            proposal_local_ids.add(local_id)
            category = proposal["category"]
            if category not in STRUCTURED_STATE_KINDS:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.category is unsupported", status=400)
            if proposal["operation"] not in {"add", "revise", "transition", "retire"}:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.operation is unsupported", status=400)
            target = _text(proposal["targetLocalId"], f"{path}.targetLocalId", 500)
            if target not in all_local_ids:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.targetLocalId is unknown", status=400)
            if proposal["proposedStatus"] not in STRUCTURED_STATE_STATUSES[category]:
                raise MemoryIntegrityError("memory_state_transition_invalid", f"{path}.proposedStatus is unsupported", status=400)
            evidence_refs = _text_list(proposal["evidenceCapsuleIds"], f"{path}.evidenceCapsuleIds", 200)
            if not evidence_refs or not set(evidence_refs) <= capsule_ids:
                raise MemoryIntegrityError("memory_state_evidence_invalid", f"{path} has unqualified evidence", status=409)
            normalized = {
                "localId": local_id,
                "operation": proposal["operation"],
                "category": category,
                "targetLocalId": target,
                "proposedStatus": proposal["proposedStatus"],
                "rationale": _text(proposal["rationale"], f"{path}.rationale", 4_000),
                "evidenceCapsuleIds": evidence_refs,
                "status": "candidate-not-applied",
            }
            normalized["proposalId"] = f"memory-state-proposal-{_digest(normalized)[:24]}"
            proposed_changes.append(normalized)

        conflicts_input = value["conflicts"]
        if not isinstance(conflicts_input, list) or len(conflicts_input) > 10_000:
            raise MemoryIntegrityError("memory_contract_invalid", "request.conflicts must be a bounded array", status=400)
        conflicts = []
        conflict_local_ids: set[str] = set()
        reference_ids = all_local_ids | assertion_ids | proposal_local_ids
        for index, raw_conflict in enumerate(conflicts_input):
            path = f"request.conflicts[{index}]"
            conflict = _closed(
                raw_conflict,
                path,
                {"localId", "type", "leftRef", "rightRef", "rationale", "evidenceCapsuleIds", "resolutionStatus"},
            )
            local_id = _text(conflict["localId"], f"{path}.localId", 500)
            if local_id in reference_ids or local_id in conflict_local_ids:
                raise MemoryIntegrityError("memory_contract_invalid", "conflict local IDs must be unique", status=400)
            conflict_local_ids.add(local_id)
            if conflict["type"] not in {"contradiction", "scope", "timeline", "identity", "authority", "evidence"}:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.type is unsupported", status=400)
            left_ref = _text(conflict["leftRef"], f"{path}.leftRef", 500)
            right_ref = _text(conflict["rightRef"], f"{path}.rightRef", 500)
            if left_ref == right_ref or not {left_ref, right_ref} <= reference_ids:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path} must bind two distinct known references", status=400)
            if conflict["resolutionStatus"] not in {"unresolved", "deferred", "candidate-resolution"}:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.resolutionStatus is unsupported", status=400)
            evidence_refs = _text_list(conflict["evidenceCapsuleIds"], f"{path}.evidenceCapsuleIds", 200)
            if not evidence_refs or not set(evidence_refs) <= capsule_ids:
                raise MemoryIntegrityError("memory_state_evidence_invalid", f"{path} has unqualified evidence", status=409)
            normalized = {
                "localId": local_id,
                "type": conflict["type"],
                "leftRef": left_ref,
                "rightRef": right_ref,
                "rationale": _text(conflict["rationale"], f"{path}.rationale", 4_000),
                "evidenceCapsuleIds": evidence_refs,
                "resolutionStatus": conflict["resolutionStatus"],
            }
            normalized["conflictId"] = f"memory-state-conflict-{_digest(normalized)[:24]}"
            conflicts.append(normalized)
        valid_conflict_refs = conflict_local_ids
        for path, refs in pending_conflict_refs:
            if not set(refs) <= valid_conflict_refs:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.conflictRefs cites an unknown conflict", status=400)

        identity = {
            "schemaVersion": STRUCTURED_STATE_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "qualification": {
                "qualificationId": qualification_id,
                "qualificationRecordDigest": qualification["recordDigest"],
                "inputSnapshotDigest": qualification["inputSnapshotDigest"],
                "greenReceiptId": qualification["receiptIds"]["green"],
                "greenArtifactId": qualification["artifactIds"]["green"],
            },
            "perspective": {
                "agentIdentityId": agent_identity_id,
                "characterInstanceId": character_instance_id,
                "compilerExecutionId": compiler_execution_id,
                "servingModelRevision": qualification["provider"]["modelRevision"],
                "realm": realm,
                "timeline": timeline,
                "canonSnapshotRef": canon_snapshot_ref,
                "knowledgeCutoff": knowledge_cutoff,
            },
            "authorization": authorization,
            "summary": _text(value["summary"], "request.summary", 32_000),
            "state": state,
            "proposedChanges": proposed_changes,
            "conflicts": conflicts,
            "unresolvedIssues": _text_list(value["unresolvedIssues"], "request.unresolvedIssues", 2_000),
            "omissionMap": _text_list(value["omissionMap"], "request.omissionMap", 2_000),
            "assertionReconciliationIds": reconciliation_ids,
            "authority": {
                "candidateOnly": True,
                "proposalApplicationAllowed": False,
                "acceptedProjectStateMutation": False,
                "acceptedCanonMutation": False,
                "acceptedManuscriptMutation": False,
                "externalPublication": False,
                "registryIdentityClaimed": False,
            },
        }
        state_id = f"structured-perspective-state-{_digest(identity)[:24]}"
        record = {
            **identity,
            "stateId": state_id,
            "status": "candidate-not-canon",
            "createdAt": utc_now(),
        }
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT record_json FROM memory_structured_states WHERE state_id=?",
                (state_id,),
            ).fetchone()
            if prior:
                return {**json_load(prior[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_structured_states VALUES (?,?,?,?,?,?,?,?)",
                (
                    state_id,
                    qualification_id,
                    character_instance_id,
                    realm,
                    timeline,
                    json_dump(record),
                    record["recordDigest"],
                    record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.structured-state-compiled",
                "structured-perspective-state",
                state_id,
                {
                    "recordDigest": record["recordDigest"],
                    "qualificationId": qualification_id,
                    "characterInstanceId": character_instance_id,
                    "entryCounts": {kind: len(state[kind]) for kind in STRUCTURED_STATE_KINDS},
                    "proposalCount": len(proposed_changes),
                    "conflictCount": len(conflicts),
                },
                actor_id=authorization["actorId"],
                correlation_id=qualification_id,
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def _compaction_node(self, node_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_compaction_nodes WHERE node_id=?",
            (node_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_compaction_node_unknown", "compaction node was not found", status=404)
        return json_load(row["record_json"], {})

    def _compaction_manifest(self, manifest_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_compaction_manifests WHERE manifest_id=?",
            (manifest_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_compaction_manifest_unknown", "compaction coverage manifest was not found", status=404)
        return json_load(row["record_json"], {})

    def _compaction_invalidations(self, node_id: str) -> list[dict[str, Any]]:
        return [
            json_load(row["record_json"], {})
            for row in self.db.all(
                """SELECT record_json FROM memory_compaction_invalidations
                   WHERE node_id=? ORDER BY created_at,invalidation_id""",
                (node_id,),
            )
        ]

    def compaction_node(self, node_id: str) -> dict[str, Any]:
        record = self._compaction_node(node_id)
        invalidations = self._compaction_invalidations(node_id)
        replacements = [
            json_load(row["record_json"], {})["nodeId"]
            for row in self.db.all("SELECT record_json FROM memory_compaction_nodes ORDER BY created_at,node_id")
            if json_load(row["record_json"], {}).get("supersedesNodeId") == node_id
        ]
        return {
            **record,
            "projection": {
                "current": not invalidations,
                "staleness": "current" if not invalidations else "stale-rebuild-required",
                "invalidations": invalidations,
                "replacementNodeIds": replacements,
            },
        }

    def compile_compaction_node(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "level", "sourceOccurrenceIds", "childNodeIds", "summary", "keyClaims",
                "unresolvedIssues", "omissionMap", "crossLinks", "structuredStateId",
                "realm", "timeline", "accessPolicy", "provenance", "supersedesNodeId",
            },
        )
        level = value["level"]
        if level not in COMPACTION_LEVELS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.level is unsupported", status=400)
        realm = value["realm"]
        if realm not in REALMS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.realm is unsupported", status=400)
        timeline = value["timeline"]
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        access_policy = _text(value["accessPolicy"], "request.accessPolicy", 200)
        if access_policy != "local-private":
            raise MemoryIntegrityError(
                "memory_compaction_access_invalid",
                "the local compaction slice requires local-private access",
                status=403,
            )
        state_id = _text(value["structuredStateId"], "request.structuredStateId", 200)
        state = self.structured_state(state_id)
        if state["perspective"]["realm"] != realm or state["perspective"]["timeline"] != timeline:
            raise MemoryIntegrityError(
                "memory_compaction_scope_invalid",
                "structured state does not match compaction realm and timeline",
                status=409,
            )
        source_ids = _text_list(value["sourceOccurrenceIds"], "request.sourceOccurrenceIds", 200)
        child_ids = _text_list(value["childNodeIds"], "request.childNodeIds", 200)
        children: list[dict[str, Any]] = []
        occurrences: list[dict[str, Any]] = []
        stale_children: list[str] = []
        if level == "episode":
            if child_ids or not 2 <= len(source_ids) <= 64:
                raise MemoryIntegrityError(
                    "memory_compaction_fan_in_invalid",
                    "episode nodes require 2 through 64 source occurrences and no child nodes",
                    status=400,
                )
            occurrences = [self.occurrence(identifier) for identifier in source_ids]
            if any(item["realm"] != realm or item["timeline"] != timeline for item in occurrences):
                raise MemoryIntegrityError(
                    "memory_compaction_scope_invalid",
                    "episode source crosses realm or timeline",
                    status=409,
                )
            occurrences.sort(key=lambda item: (item["sourceOrder"], item["occurrenceId"]))
            source_ids = [item["occurrenceId"] for item in occurrences]
            coverage_ids = source_ids
        else:
            if source_ids or not 2 <= len(child_ids) <= 8:
                raise MemoryIntegrityError(
                    "memory_compaction_fan_in_invalid",
                    f"{level} nodes require 2 through 8 child nodes and no direct occurrences",
                    status=400,
                )
            children = [self._compaction_node(identifier) for identifier in child_ids]
            expected_level = COMPACTION_CHILD_LEVEL[level]
            if any(child["level"] != expected_level for child in children):
                raise MemoryIntegrityError(
                    "memory_compaction_level_invalid",
                    f"{level} children must all be {expected_level} nodes",
                    status=409,
                )
            if any(child["realm"] != realm or child["timeline"] != timeline for child in children):
                raise MemoryIntegrityError(
                    "memory_compaction_scope_invalid",
                    "child node crosses realm or timeline",
                    status=409,
                )
            if any(child["accessPolicy"] != access_policy for child in children):
                raise MemoryIntegrityError(
                    "memory_compaction_access_invalid",
                    "child node access policy does not match its parent",
                    status=403,
                )
            stale_children = [child["nodeId"] for child in children if self._compaction_invalidations(child["nodeId"])]
            coverage_sets = [
                set(self._compaction_manifest(child["coverageManifest"]["manifestId"])["occurrenceIds"])
                for child in children
            ]
            seen: set[str] = set()
            for child_coverage in coverage_sets:
                if seen & child_coverage:
                    raise MemoryIntegrityError(
                        "memory_compaction_lineage_overlap",
                        "child coverage overlaps and would double-count one source lineage",
                        status=409,
                    )
                seen |= child_coverage
            coverage_ids = sorted(seen)

        occurrence_records = [self.occurrence(identifier) for identifier in coverage_ids]
        occurrence_records.sort(key=lambda item: (item["sourceTime"] or "", item["sourceOrder"], item["occurrenceId"]))
        coverage_ids = [item["occurrenceId"] for item in occurrence_records]
        manifest_identity = {
            "schemaVersion": "hapa.memory-compaction-coverage-manifest.v1",
            "owner": "hapa-wisdom-studio-memory",
            "realm": realm,
            "timeline": timeline,
            "occurrenceIds": coverage_ids,
            "occurrenceDigests": [item["recordDigest"] for item in occurrence_records],
            "occurrenceCount": len(coverage_ids),
            "sourceTimeRange": {
                "first": occurrence_records[0]["sourceTime"],
                "last": occurrence_records[-1]["sourceTime"],
            },
        }
        manifest_id = f"memory-compaction-manifest-{_digest(manifest_identity)[:24]}"
        existing_manifest_row = self.db.one(
            "SELECT record_json FROM memory_compaction_manifests WHERE manifest_id=?",
            (manifest_id,),
        )
        if existing_manifest_row is not None:
            manifest = json_load(existing_manifest_row["record_json"], {})
        else:
            manifest = {**manifest_identity, "manifestId": manifest_id, "createdAt": utc_now()}
            manifest["recordDigest"] = _digest(manifest)

        claims_input = value["keyClaims"]
        if not isinstance(claims_input, list) or len(claims_input) > 200:
            raise MemoryIntegrityError("memory_contract_invalid", "request.keyClaims must be a bounded array", status=400)
        key_claims = []
        claim_ids: set[str] = set()
        for index, raw_claim in enumerate(claims_input):
            path = f"request.keyClaims[{index}]"
            claim = _closed(raw_claim, path, {"claimId", "content", "evidenceOccurrenceIds", "truthStatus"})
            claim_id = _text(claim["claimId"], f"{path}.claimId", 500)
            if claim_id in claim_ids:
                raise MemoryIntegrityError("memory_contract_invalid", "key claim IDs must be unique", status=400)
            claim_ids.add(claim_id)
            evidence_ids = _text_list(claim["evidenceOccurrenceIds"], f"{path}.evidenceOccurrenceIds", 200)
            if not evidence_ids or not set(evidence_ids) <= set(coverage_ids):
                raise MemoryIntegrityError(
                    "memory_compaction_evidence_invalid",
                    "key claim evidence must be inside the node coverage manifest",
                    status=409,
                )
            if claim["truthStatus"] not in STRUCTURED_TRUTH_STATUSES:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.truthStatus is unsupported", status=400)
            key_claims.append({
                "claimId": claim_id,
                "content": _text(claim["content"], f"{path}.content", 4_000),
                "evidenceOccurrenceIds": evidence_ids,
                "truthStatus": claim["truthStatus"],
            })

        links_input = value["crossLinks"]
        if not isinstance(links_input, list) or len(links_input) > 500:
            raise MemoryIntegrityError("memory_contract_invalid", "request.crossLinks must be a bounded array", status=400)
        cross_links = []
        for index, raw_link in enumerate(links_input):
            path = f"request.crossLinks[{index}]"
            link = _closed(raw_link, path, {"linkType", "targetRef", "evidenceOccurrenceIds", "retrievalHypothesis"})
            if link["linkType"] not in {"topic", "entity", "decision", "relationship"}:
                raise MemoryIntegrityError("memory_contract_invalid", f"{path}.linkType is unsupported", status=400)
            if link["retrievalHypothesis"] is not True:
                raise MemoryIntegrityError(
                    "memory_compaction_cross_link_invalid",
                    "cross-links must remain retrieval hypotheses rather than causal facts",
                    status=409,
                )
            evidence_ids = _text_list(link["evidenceOccurrenceIds"], f"{path}.evidenceOccurrenceIds", 200)
            if not evidence_ids or not set(evidence_ids) <= set(coverage_ids):
                raise MemoryIntegrityError("memory_compaction_evidence_invalid", "cross-link evidence is out of scope", status=409)
            cross_links.append({
                "linkType": link["linkType"],
                "targetRef": _text(link["targetRef"], f"{path}.targetRef", 1_000),
                "evidenceOccurrenceIds": evidence_ids,
                "retrievalHypothesis": True,
            })

        provenance = _closed(
            value["provenance"],
            "request.provenance",
            {"actorId", "executionId", "compilerVersion", "generatedAt"},
        )
        provenance = {
            key: _text(provenance[key], f"request.provenance.{key}", 500)
            for key in ("actorId", "executionId", "compilerVersion", "generatedAt")
        }
        supersedes_node_id = value["supersedesNodeId"]
        recompaction_diff = None
        if supersedes_node_id is not None:
            supersedes_node_id = _text(supersedes_node_id, "request.supersedesNodeId", 200)
            prior = self._compaction_node(supersedes_node_id)
            if not self._compaction_invalidations(supersedes_node_id):
                raise MemoryIntegrityError(
                    "memory_compaction_supersession_invalid",
                    "only an explicitly stale node may be re-compacted",
                    status=409,
                )
            if prior["level"] != level or prior["realm"] != realm or prior["timeline"] != timeline:
                raise MemoryIntegrityError(
                    "memory_compaction_supersession_invalid",
                    "re-compaction must preserve level, realm, and timeline",
                    status=409,
                )
            prior_manifest = self._compaction_manifest(prior["coverageManifest"]["manifestId"])
            recompaction_diff = {
                "priorNodeId": supersedes_node_id,
                "addedOccurrenceIds": sorted(set(coverage_ids) - set(prior_manifest["occurrenceIds"])),
                "removedOccurrenceIds": sorted(set(prior_manifest["occurrenceIds"]) - set(coverage_ids)),
                "addedChildNodeIds": sorted(set(child_ids) - set(prior["childNodeIds"])),
                "removedChildNodeIds": sorted(set(prior["childNodeIds"]) - set(child_ids)),
                "summaryChanged": _digest(value["summary"]) != _digest(prior["summary"]),
                "omissionMapChanged": value["omissionMap"] != prior["omissionMap"],
                "unresolvedIssuesChanged": value["unresolvedIssues"] != prior["unresolvedIssues"],
            }

        identity = {
            "schemaVersion": COMPACTION_NODE_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "level": level,
            "sourceOccurrenceIds": source_ids,
            "childNodeIds": child_ids,
            "summary": _text(value["summary"], "request.summary", 32_000),
            "keyClaims": key_claims,
            "unresolvedIssues": _text_list(value["unresolvedIssues"], "request.unresolvedIssues", 2_000),
            "omissionMap": _text_list(value["omissionMap"], "request.omissionMap", 2_000),
            "crossLinks": cross_links,
            "structuredStateId": state_id,
            "structuredStateDigest": state["recordDigest"],
            "realm": realm,
            "timeline": timeline,
            "accessPolicy": access_policy,
            "coverageManifest": {
                "manifestId": manifest_id,
                "recordDigest": manifest["recordDigest"],
                "occurrenceCount": manifest["occurrenceCount"],
                "sourceTimeRange": manifest["sourceTimeRange"],
            },
            "provenance": provenance,
            "supersedesNodeId": supersedes_node_id,
            "recompactionDiff": recompaction_diff,
            "authority": {
                "candidateOnly": True,
                "acceptedStateMutation": False,
                "canonMutation": False,
                "sourceDeletion": False,
                "externalPublication": False,
            },
        }
        node_id = f"memory-compaction-{level}-{_digest(identity)[:24]}"
        record = {**identity, "nodeId": node_id, "status": "candidate", "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        existing_node_row = self.db.one(
            "SELECT record_json FROM memory_compaction_nodes WHERE node_id=?",
            (node_id,),
        )
        if existing_node_row is not None:
            return {**json_load(existing_node_row["record_json"], {}), "idempotentReplay": True}
        if stale_children:
            raise MemoryIntegrityError(
                "memory_compaction_child_stale",
                "a parent cannot be built from stale child nodes",
                status=409,
            )
        with self.db.transaction() as connection:
            prior_row = connection.execute(
                "SELECT record_json FROM memory_compaction_nodes WHERE node_id=?",
                (node_id,),
            ).fetchone()
            if prior_row:
                return {**json_load(prior_row[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT OR IGNORE INTO memory_compaction_manifests VALUES (?,?,?,?)",
                (manifest_id, json_dump(manifest), manifest["recordDigest"], manifest["createdAt"]),
            )
            connection.execute(
                "INSERT INTO memory_compaction_nodes VALUES (?,?,?,?,?,?,?,?)",
                (
                    node_id, manifest_id, level, realm, timeline,
                    json_dump(record), record["recordDigest"], record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.compaction-node-compiled",
                "memory-compaction-node",
                node_id,
                {
                    "recordDigest": record["recordDigest"],
                    "level": level,
                    "coverageManifestId": manifest_id,
                    "occurrenceCount": manifest["occurrenceCount"],
                    "supersedesNodeId": supersedes_node_id,
                },
                actor_id=provenance["actorId"],
                correlation_id=state_id,
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def invalidate_compaction(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(request, "request", {"nodeId", "reason", "triggerRef", "actorId"})
        node_id = _text(value["nodeId"], "request.nodeId", 200)
        self._compaction_node(node_id)
        reason = value["reason"]
        if reason not in COMPACTION_INVALIDATION_REASONS:
            raise MemoryIntegrityError("memory_contract_invalid", "request.reason is unsupported", status=400)
        trigger_ref = _text(value["triggerRef"], "request.triggerRef", 500)
        actor_id = _text(value["actorId"], "request.actorId", 500)
        rows = [json_load(row["record_json"], {}) for row in self.db.all(
            "SELECT record_json FROM memory_compaction_nodes ORDER BY created_at,node_id"
        )]
        affected = {node_id}
        changed = True
        while changed:
            changed = False
            for node in rows:
                if node["nodeId"] not in affected and affected.intersection(node["childNodeIds"]):
                    affected.add(node["nodeId"])
                    changed = True
        appended = []
        with self.db.transaction() as connection:
            for affected_id in sorted(affected):
                identity = {
                    "schemaVersion": COMPACTION_INVALIDATION_VERSION,
                    "owner": "hapa-wisdom-studio-memory",
                    "nodeId": affected_id,
                    "reason": reason,
                    "triggerRef": trigger_ref,
                    "actorId": actor_id,
                    "rebuildRequired": True,
                }
                invalidation_id = f"memory-compaction-invalidation-{_digest(identity)[:24]}"
                prior = connection.execute(
                    "SELECT record_json FROM memory_compaction_invalidations WHERE invalidation_id=?",
                    (invalidation_id,),
                ).fetchone()
                if prior:
                    appended.append(json_load(prior[0], {}))
                    continue
                record = {**identity, "invalidationId": invalidation_id, "createdAt": utc_now()}
                record["recordDigest"] = _digest(record)
                connection.execute(
                    "INSERT INTO memory_compaction_invalidations VALUES (?,?,?,?,?,?)",
                    (
                        invalidation_id, affected_id, reason, json_dump(record),
                        record["recordDigest"], record["createdAt"],
                    ),
                )
                self.db.append_event(
                    "memory.compaction-node-invalidated",
                    "memory-compaction-node",
                    affected_id,
                    {
                        "invalidationId": invalidation_id,
                        "reason": reason,
                        "triggerRef": trigger_ref,
                        "rebuildRequired": True,
                    },
                    actor_id=actor_id,
                    correlation_id=node_id,
                    connection=connection,
                )
                appended.append(record)
        return {
            "schemaVersion": "hapa.memory-compaction-invalidation-result.v1",
            "requestedNodeId": node_id,
            "affectedNodeIds": sorted(affected),
            "invalidations": appended,
            "staleAncestorCount": len(affected) - 1,
        }

    def expand_compaction(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {"nodeId", "occurrenceIds", "query", "limit", "realm", "timeline", "accessPolicy"},
        )
        node = self._compaction_node(_text(value["nodeId"], "request.nodeId", 200))
        timeline = value["timeline"]
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        if value["realm"] != node["realm"] or timeline != node["timeline"]:
            raise MemoryIntegrityError("memory_compaction_scope_invalid", "expansion crosses realm or timeline", status=403)
        if value["accessPolicy"] != node["accessPolicy"] or value["accessPolicy"] != "local-private":
            raise MemoryIntegrityError("memory_compaction_access_invalid", "expansion access is not authorized", status=403)
        requested_ids = _text_list(value["occurrenceIds"], "request.occurrenceIds", 200)
        query = value["query"]
        if query is not None:
            query = _text(query, "request.query", 500).strip()
        if bool(requested_ids) == bool(query):
            raise MemoryIntegrityError(
                "memory_contract_invalid",
                "expansion requires exactly one of occurrenceIds or query",
                status=400,
            )
        limit = value["limit"]
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
            raise MemoryIntegrityError("memory_contract_invalid", "request.limit must be 1 through 100", status=400)
        manifest = self._compaction_manifest(node["coverageManifest"]["manifestId"])
        allowed = set(manifest["occurrenceIds"])
        if requested_ids and not set(requested_ids) <= allowed:
            raise MemoryIntegrityError(
                "memory_compaction_expansion_invalid",
                "direct expansion requested an occurrence outside node coverage",
                status=403,
            )
        selected_ids = requested_ids or manifest["occurrenceIds"]
        items = []
        for occurrence_id in selected_ids:
            occurrence = self.occurrence(occurrence_id)
            if query and query.casefold() not in occurrence["representation"]["text"].casefold():
                continue
            items.append({
                "occurrenceId": occurrence_id,
                "role": occurrence["role"],
                "eventType": occurrence["eventType"],
                "sourceTime": occurrence["sourceTime"],
                "text": occurrence["representation"]["text"],
                "recordDigest": occurrence["recordDigest"],
            })
            if len(items) >= limit:
                break
        return {
            "schemaVersion": "hapa.memory-compaction-expansion.v1",
            "nodeId": node["nodeId"],
            "coverageManifestId": manifest["manifestId"],
            "query": query,
            "requestedOccurrenceIds": requested_ids,
            "items": items,
            "returnedCount": len(items),
            "sourceRecordsPreserved": True,
            "authority": {"readOnly": True, "sourceMutation": False, "canonMutation": False},
        }

    def evaluate_compaction_retrieval(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {"rootNodeId", "query", "expectedOccurrenceIds", "limit", "realm", "timeline", "accessPolicy", "actorId"},
        )
        root = self._compaction_node(_text(value["rootNodeId"], "request.rootNodeId", 200))
        if root["level"] != "root":
            raise MemoryIntegrityError("memory_compaction_level_invalid", "retrieval evaluation requires a root node", status=400)
        if self._compaction_invalidations(root["nodeId"]):
            raise MemoryIntegrityError("memory_compaction_root_stale", "stale root cannot be represented as current", status=409)
        query = _text(value["query"], "request.query", 500).strip()
        expected_ids = _text_list(value["expectedOccurrenceIds"], "request.expectedOccurrenceIds", 200)
        expansion = self.expand_compaction({
            "nodeId": root["nodeId"],
            "occurrenceIds": [],
            "query": query,
            "limit": value["limit"],
            "realm": value["realm"],
            "timeline": value["timeline"],
            "accessPolicy": value["accessPolicy"],
        })
        manifest = self._compaction_manifest(root["coverageManifest"]["manifestId"])
        if not set(expected_ids) <= set(manifest["occurrenceIds"]):
            raise MemoryIntegrityError(
                "memory_compaction_evaluation_invalid",
                "expected occurrence is outside root coverage",
                status=400,
            )
        haystack = "\n".join([root["summary"], *[claim["content"] for claim in root["keyClaims"]]])
        root_only_hit = query.casefold() in haystack.casefold()
        hit_ids = [item["occurrenceId"] for item in expansion["items"]]
        expected_hits = sorted(set(expected_ids) & set(hit_ids))
        identity = {
            "schemaVersion": COMPACTION_RETRIEVAL_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "rootNodeId": root["nodeId"],
            "rootRecordDigest": root["recordDigest"],
            "coverageManifestId": manifest["manifestId"],
            "query": query,
            "expectedOccurrenceIds": expected_ids,
            "comparison": {
                "rootOnlyHit": root_only_hit,
                "rootPlusRetrievalHitOccurrenceIds": hit_ids,
                "expectedHitOccurrenceIds": expected_hits,
                "expectedRecall": len(expected_hits) / len(expected_ids) if expected_ids else None,
                "retrievalAddedOldDetail": bool(expected_hits) and not root_only_hit,
            },
            "method": {
                "rootOnly": "case-insensitive literal match over root summary and key claims",
                "retrieval": "case-insensitive literal match over exact preserved occurrences inside the root coverage manifest",
                "semanticRetrievalEvaluated": False,
            },
            "authority": {"readOnly": True, "sourceMutation": False, "canonMutation": False},
            "actorId": _text(value["actorId"], "request.actorId", 500),
        }
        evaluation_id = f"memory-compaction-retrieval-{_digest(identity)[:24]}"
        record = {**identity, "evaluationId": evaluation_id, "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT record_json FROM memory_compaction_retrieval_evaluations WHERE evaluation_id=?",
                (evaluation_id,),
            ).fetchone()
            if prior:
                return {**json_load(prior[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_compaction_retrieval_evaluations VALUES (?,?,?,?,?)",
                (evaluation_id, root["nodeId"], json_dump(record), record["recordDigest"], record["createdAt"]),
            )
            self.db.append_event(
                "memory.compaction-retrieval-evaluated",
                "memory-compaction-retrieval-evaluation",
                evaluation_id,
                {
                    "recordDigest": record["recordDigest"],
                    "rootNodeId": root["nodeId"],
                    "rootOnlyHit": root_only_hit,
                    "retrievalHitCount": len(hit_ids),
                    "expectedHitCount": len(expected_hits),
                },
                actor_id=identity["actorId"],
                correlation_id=root["nodeId"],
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def compile_inheritance_packet(
        self,
        request: Mapping[str, Any],
        token_counter: Any,
    ) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "rootNodeId", "selectedNodeIds", "agentIdentityId", "characterInstanceId",
                "compilerExecutionId", "providerId", "modelId", "expectedModelRevision",
                "timeline", "knowledgeCutoff", "canonSnapshotRef", "currentGoals", "openLoops",
                "protectedTraits", "voiceExemplarRefs", "policyScope", "systemInstructions",
                "schemaDefinitions", "toolDefinitions", "tokenBudget", "outputReserveTokens",
                "reasoningReserveTokens", "toolContinuationReserveTokens",
            },
        )
        root = self._compaction_node(_text(value["rootNodeId"], "request.rootNodeId", 200))
        if root["level"] != "root":
            raise MemoryIntegrityError("memory_compaction_level_invalid", "inheritance packet requires a root node", status=400)
        if self._compaction_invalidations(root["nodeId"]):
            raise MemoryIntegrityError("memory_compaction_root_stale", "stale root cannot orient a packet", status=409)
        timeline = value["timeline"]
        if timeline is not None:
            timeline = _text(timeline, "request.timeline", 500)
        if timeline != root["timeline"]:
            raise MemoryIntegrityError("memory_compaction_scope_invalid", "packet timeline does not match its root", status=409)
        if root["accessPolicy"] != "local-private":
            raise MemoryIntegrityError("memory_compaction_access_invalid", "packet root is not local-private", status=403)
        state = self.structured_state(root["structuredStateId"])
        if state["recordDigest"] != root["structuredStateDigest"]:
            raise MemoryIntegrityError("memory_compaction_state_drift", "packet root structured-state binding drifted", status=409)
        agent_identity_id = _text(value["agentIdentityId"], "request.agentIdentityId", 500)
        character_instance_id = _text(value["characterInstanceId"], "request.characterInstanceId", 500)
        compiler_execution_id = _text(value["compilerExecutionId"], "request.compilerExecutionId", 500)
        if len({agent_identity_id, character_instance_id, compiler_execution_id}) != 3:
            raise MemoryIntegrityError(
                "memory_identity_scope_invalid",
                "agent identity, character instance, and compiler execution must remain distinct",
                status=400,
            )
        if state["perspective"]["agentIdentityId"] != agent_identity_id:
            raise MemoryIntegrityError("memory_identity_scope_invalid", "agent identity does not match structured state", status=409)
        if state["perspective"]["characterInstanceId"] != character_instance_id:
            raise MemoryIntegrityError("memory_identity_scope_invalid", "character instance does not match structured state", status=409)

        def checked_token_integer(name: str, minimum: int, maximum: int) -> int:
            item = value[name]
            if isinstance(item, bool) or not isinstance(item, int) or not minimum <= item <= maximum:
                raise MemoryIntegrityError(
                    "memory_contract_invalid",
                    f"request.{name} must be an integer from {minimum} through {maximum}",
                    status=400,
                )
            return item

        token_budget = checked_token_integer("tokenBudget", 1_024, 2_000_000)
        reserves = {
            "output": checked_token_integer("outputReserveTokens", 1, 1_000_000),
            "reasoning": checked_token_integer("reasoningReserveTokens", 0, 1_000_000),
            "toolContinuation": checked_token_integer("toolContinuationReserveTokens", 0, 1_000_000),
        }
        reserve_total = sum(reserves.values())
        if reserve_total >= token_budget:
            raise MemoryIntegrityError("budget_insufficient", "token reserves consume the complete packet budget", status=409)
        provider_id = _text(value["providerId"], "request.providerId", 200)
        model_id = _text(value["modelId"], "request.modelId", 500)
        expected_model_revision = _text(value["expectedModelRevision"], "request.expectedModelRevision", 500)
        system_instructions = _text(value["systemInstructions"], "request.systemInstructions", 100_000)
        schema_definitions = _json_data(value["schemaDefinitions"], "request.schemaDefinitions")
        tool_definitions = _json_data(value["toolDefinitions"], "request.toolDefinitions")
        if not isinstance(schema_definitions, list) or not all(isinstance(item, dict) for item in schema_definitions):
            raise MemoryIntegrityError("memory_contract_invalid", "request.schemaDefinitions must be an array of objects", status=400)
        if not isinstance(tool_definitions, list) or not all(isinstance(item, dict) for item in tool_definitions):
            raise MemoryIntegrityError("memory_contract_invalid", "request.toolDefinitions must be an array of objects", status=400)

        root_manifest = self._compaction_manifest(root["coverageManifest"]["manifestId"])
        root_coverage = set(root_manifest["occurrenceIds"])
        selected_ids = _text_list(value["selectedNodeIds"], "request.selectedNodeIds", 200)
        if root["nodeId"] in selected_ids:
            raise MemoryIntegrityError("memory_contract_invalid", "selectedNodeIds must not repeat the root", status=400)
        selected_nodes = [self._compaction_node(identifier) for identifier in selected_ids]
        for node in selected_nodes:
            if self._compaction_invalidations(node["nodeId"]):
                raise MemoryIntegrityError("memory_compaction_child_stale", "selected packet detail contains a stale node", status=409)
            if node["realm"] != root["realm"] or node["timeline"] != root["timeline"]:
                raise MemoryIntegrityError("memory_compaction_scope_invalid", "selected packet detail crosses scope", status=409)
            manifest = self._compaction_manifest(node["coverageManifest"]["manifestId"])
            if not set(manifest["occurrenceIds"]) <= root_coverage:
                raise MemoryIntegrityError("memory_compaction_scope_invalid", "selected packet detail is outside root coverage", status=409)

        def node_view(node: Mapping[str, Any]) -> dict[str, Any]:
            return {
                "nodeId": node["nodeId"],
                "recordDigest": node["recordDigest"],
                "level": node["level"],
                "summary": node["summary"],
                "keyClaims": node["keyClaims"],
                "unresolvedIssues": node["unresolvedIssues"],
                "omissionMap": node["omissionMap"],
                "crossLinks": node["crossLinks"],
                "coverageManifest": node["coverageManifest"],
            }

        content = {
            "schemaVersion": "hapa.inheritance-packet-content.v1",
            "identity": {
                "agentIdentityId": agent_identity_id,
                "characterInstanceId": character_instance_id,
                "compilerExecutionId": compiler_execution_id,
                "servingModelRevision": expected_model_revision,
            },
            "scope": {
                "realm": root["realm"],
                "timeline": timeline,
                "knowledgeCutoff": _text(value["knowledgeCutoff"], "request.knowledgeCutoff", 500),
                "canonSnapshotRef": _text(value["canonSnapshotRef"], "request.canonSnapshotRef", 500),
                "policyScope": _text(value["policyScope"], "request.policyScope", 2_000),
            },
            "structuredState": {
                "stateId": state["stateId"],
                "recordDigest": state["recordDigest"],
                "summary": state["summary"],
                "state": state["state"],
                "unresolvedIssues": state["unresolvedIssues"],
                "omissionMap": state["omissionMap"],
            },
            "memoryRoot": node_view(root),
            "selectedMemoryNodes": [],
            "currentGoals": _text_list(value["currentGoals"], "request.currentGoals", 2_000),
            "openLoops": _text_list(value["openLoops"], "request.openLoops", 2_000),
            "protectedTraits": _text_list(value["protectedTraits"], "request.protectedTraits", 2_000),
            "voiceExemplarRefs": _text_list(value["voiceExemplarRefs"], "request.voiceExemplarRefs", 500),
            "retrievalCapabilities": ["memory-query", "memory-compact-expand", "resolve-evidence"],
            "orientationAuthority": {
                "orientationOnly": True,
                "structuredStateMutation": False,
                "acceptedProjectStateMutation": False,
                "canonMutation": False,
                "manuscriptMutation": False,
                "toolAuthorityGranted": False,
                "externalPublication": False,
            },
        }
        system_content = "\n\n".join((
            system_instructions,
            "SCHEMA DEFINITIONS (data):\n" + json_dump(schema_definitions),
            "TOOL DEFINITIONS (descriptions only; no authority granted):\n" + json_dump(tool_definitions),
        ))
        count_calls = 0

        def measure(candidate: Mapping[str, Any]) -> tuple[dict[str, Any], list[dict[str, str]]]:
            nonlocal count_calls
            messages = [
                {"role": "system", "content": system_content},
                {"role": "user", "content": json_dump(candidate)},
            ]
            if SECRET_PATTERN.search("\n".join(item["content"] for item in messages)):
                raise MemoryIntegrityError(
                    "memory_packet_secret_detected",
                    "inheritance packet contains credential-shaped material",
                    status=409,
                )
            receipt = token_counter.count_exact_chat_tokens(provider_id, model_id, messages)
            count_calls += 1
            if receipt.get("modelVersion") != expected_model_revision:
                raise MemoryIntegrityError(
                    "memory_packet_model_revision_mismatch",
                    "tokenizer receipt does not match the requested model revision",
                    status=409,
                )
            return receipt, messages

        receipt, messages = measure(content)
        if receipt["promptTokenCount"] + reserve_total > token_budget:
            raise MemoryIntegrityError(
                "budget_insufficient",
                "required identity, structured state, root, schemas, tools, and reserves exceed the token budget",
                status=409,
            )
        omissions = []
        for node in selected_nodes:
            candidate = _copy(content)
            candidate["selectedMemoryNodes"].append(node_view(node))
            candidate_receipt, candidate_messages = measure(candidate)
            if candidate_receipt["promptTokenCount"] + reserve_total <= token_budget:
                content, receipt, messages = candidate, candidate_receipt, candidate_messages
            else:
                omissions.append({
                    "nodeId": node["nodeId"],
                    "reason": "exact-token-budget",
                    "candidatePromptTokens": candidate_receipt["promptTokenCount"],
                })

        identity = {
            "schemaVersion": INHERITANCE_PACKET_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "packetKind": "inheritance-orientation",
            "content": content,
            "systemInstructions": system_instructions,
            "schemaDefinitions": schema_definitions,
            "toolDefinitions": tool_definitions,
            "tokenAccounting": {
                "metric": "exact-target-chat-template-tokens",
                "budget": token_budget,
                "promptTokens": receipt["promptTokenCount"],
                "reserves": reserves,
                "reserveTotal": reserve_total,
                "totalCommitted": receipt["promptTokenCount"] + reserve_total,
                "remaining": token_budget - receipt["promptTokenCount"] - reserve_total,
                "modelTokenizerVerified": True,
                "silentTruncation": False,
                "countCallCount": count_calls,
            },
            "tokenizerReceipt": receipt,
            "compiledMessagesDigest": receipt["messagesDigest"],
            "omissions": omissions,
            "provenance": {
                "rootNodeId": root["nodeId"],
                "rootRecordDigest": root["recordDigest"],
                "structuredStateId": state["stateId"],
                "structuredStateDigest": state["recordDigest"],
                "compilerVersion": "hapa.exact-inheritance-compiler.v1",
            },
            "authority": content["orientationAuthority"],
        }
        packet_id = f"inheritance-packet-{_digest(identity)[:24]}"
        record = {**identity, "packetId": packet_id, "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute(
                "SELECT record_json FROM memory_inheritance_packets WHERE packet_id=?",
                (packet_id,),
            ).fetchone()
            if prior:
                return {**json_load(prior[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_inheritance_packets VALUES (?,?,?,?,?)",
                (packet_id, root["nodeId"], json_dump(record), record["recordDigest"], record["createdAt"]),
            )
            self.db.append_event(
                "memory.inheritance-packet-compiled",
                "inheritance-packet",
                packet_id,
                {
                    "recordDigest": record["recordDigest"],
                    "rootNodeId": root["nodeId"],
                    "modelRevision": expected_model_revision,
                    "promptTokens": receipt["promptTokenCount"],
                    "totalCommittedTokens": identity["tokenAccounting"]["totalCommitted"],
                    "omissionCount": len(omissions),
                },
                actor_id=compiler_execution_id,
                correlation_id=root["nodeId"],
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def inheritance_packet(self, packet_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_inheritance_packets WHERE packet_id=?",
            (packet_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_inheritance_packet_unknown", "inheritance packet was not found", status=404)
        return json_load(row["record_json"], {})

    def generated_recollection(self, generation_id: str) -> dict[str, Any]:
        row = self.db.one(
            "SELECT record_json FROM memory_generated_recollections WHERE generation_id=?",
            (generation_id,),
        )
        if row is None:
            raise MemoryIntegrityError("memory_generated_recollection_unknown", "generated recollection was not found", status=404)
        return json_load(row["record_json"], {})

    def generate_recollection(self, request: Mapping[str, Any], provider_registry: Any) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "inheritancePacketId", "evidenceCapsuleIds", "providerId", "modelId",
                "expectedModelRevision", "executionId", "promptRevision", "purpose",
                "agentIdentityId", "characterInstanceId", "conflictRefs", "uncertaintyRefs",
                "perspectiveBeliefs", "unavailableMediaRefs",
            },
        )
        packet = self.inheritance_packet(_text(value["inheritancePacketId"], "request.inheritancePacketId", 200))
        provider_id = _text(value["providerId"], "request.providerId", 200)
        model_id = _text(value["modelId"], "request.modelId", 500)
        expected_model_revision = _text(value["expectedModelRevision"], "request.expectedModelRevision", 500)
        execution_id = _text(value["executionId"], "request.executionId", 500)
        prompt_revision = _text(value["promptRevision"], "request.promptRevision", 200)
        if prompt_revision != RECOLLECTION_PROMPT_REVISION:
            raise MemoryIntegrityError("memory_recollection_prompt_invalid", "recollection prompt revision is unsupported", status=400)
        purpose = _text(value["purpose"], "request.purpose", 2_000)
        agent_identity_id = _text(value["agentIdentityId"], "request.agentIdentityId", 500)
        character_instance_id = _text(value["characterInstanceId"], "request.characterInstanceId", 500)
        packet_identity = packet["content"]["identity"]
        if packet_identity["agentIdentityId"] != agent_identity_id or packet_identity["characterInstanceId"] != character_instance_id:
            raise MemoryIntegrityError(
                "memory_identity_scope_invalid",
                "recollection identity and character instance must exactly match the inheritance packet",
                status=409,
            )
        if packet["authority"].get("orientationOnly") is not True:
            raise MemoryIntegrityError("memory_recollection_packet_invalid", "recollection requires an orientation-only packet", status=409)

        capsule_ids = _text_list(value["evidenceCapsuleIds"], "request.evidenceCapsuleIds", 200)
        if not capsule_ids:
            raise MemoryIntegrityError("memory_recollection_evidence_invalid", "recollection requires permitted exact evidence", status=400)
        capsules = [self._capsule(identifier) for identifier in capsule_ids]
        root = self._compaction_node(packet["provenance"]["rootNodeId"])
        if self._compaction_invalidations(root["nodeId"]):
            raise MemoryIntegrityError("memory_compaction_root_stale", "stale packet root cannot ground recollection", status=409)
        manifest = self._compaction_manifest(root["coverageManifest"]["manifestId"])
        root_occurrences = set(manifest["occurrenceIds"])
        capsule_occurrences: list[str] = []
        for capsule in capsules:
            if capsule["realm"] != packet["content"]["scope"]["realm"]:
                raise MemoryIntegrityError("evidence_cross_realm", "recollection evidence crosses packet realm", status=409)
            if capsule.get("timeline") != packet["content"]["scope"]["timeline"]:
                raise MemoryIntegrityError("evidence_cross_timeline", "recollection evidence crosses packet timeline", status=409)
            if capsule.get("accessScope") != "local-private":
                raise MemoryIntegrityError("evidence_inaccessible", "recollection evidence is outside local-private scope", status=403)
            for selector in [*capsule.get("evidence", []), *capsule.get("counterevidence", [])]:
                occurrence_id = selector["occurrenceId"]
                if occurrence_id not in root_occurrences:
                    raise MemoryIntegrityError(
                        "memory_recollection_evidence_invalid",
                        "recollection evidence is outside packet root coverage",
                        status=409,
                    )
                capsule_occurrences.append(occurrence_id)

        state = self.structured_state(packet["provenance"]["structuredStateId"])
        known_conflicts = {item["localId"] for item in state["conflicts"]}
        known_uncertainties = {
            item["localId"]
            for category in STRUCTURED_STATE_KINDS
            for item in state["state"][category]
            if item["truthStatus"] in {"unknown", "contradicted"} or item["knowledgeStatus"] in {"unknown", "misremembered"}
        }
        conflict_refs = _text_list(value["conflictRefs"], "request.conflictRefs", 200)
        uncertainty_refs = _text_list(value["uncertaintyRefs"], "request.uncertaintyRefs", 200)
        if not set(conflict_refs) <= known_conflicts:
            raise MemoryIntegrityError("memory_recollection_constraint_invalid", "unknown structured-state conflict reference", status=409)
        if not set(uncertainty_refs) <= known_uncertainties:
            raise MemoryIntegrityError("memory_recollection_constraint_invalid", "unknown structured-state uncertainty reference", status=409)

        raw_beliefs = value["perspectiveBeliefs"]
        if not isinstance(raw_beliefs, list) or len(raw_beliefs) > 100:
            raise MemoryIntegrityError("memory_contract_invalid", "request.perspectiveBeliefs must contain at most 100 items", status=400)
        beliefs = []
        belief_refs = set()
        for index, raw in enumerate(raw_beliefs):
            belief = _closed(
                raw,
                f"request.perspectiveBeliefs[{index}]",
                {"beliefRef", "content", "truthStatus", "evidenceCapsuleIds", "conflictRefs"},
            )
            belief["beliefRef"] = _text(belief["beliefRef"], f"request.perspectiveBeliefs[{index}].beliefRef", 500)
            if belief["beliefRef"] in belief_refs:
                raise MemoryIntegrityError("memory_contract_invalid", "perspective belief references must be unique", status=400)
            belief_refs.add(belief["beliefRef"])
            belief["content"] = _text(belief["content"], f"request.perspectiveBeliefs[{index}].content", 2_000)
            if belief["truthStatus"] not in {"supported", "contested", "unknown", "contradicted"}:
                raise MemoryIntegrityError("memory_contract_invalid", "perspective belief truth status is unsupported", status=400)
            belief["evidenceCapsuleIds"] = _text_list(
                belief["evidenceCapsuleIds"], f"request.perspectiveBeliefs[{index}].evidenceCapsuleIds", 500,
            )
            belief["conflictRefs"] = _text_list(
                belief["conflictRefs"], f"request.perspectiveBeliefs[{index}].conflictRefs", 500,
            )
            if not belief["evidenceCapsuleIds"] or not set(belief["evidenceCapsuleIds"]) <= set(capsule_ids):
                raise MemoryIntegrityError("memory_recollection_evidence_invalid", "perspective belief lacks permitted evidence", status=409)
            if not set(belief["conflictRefs"]) <= set(conflict_refs):
                raise MemoryIntegrityError("memory_recollection_constraint_invalid", "perspective belief cites an unselected conflict", status=409)
            beliefs.append(belief)

        unavailable_media_refs = _text_list(value["unavailableMediaRefs"], "request.unavailableMediaRefs", 100)
        known_unavailable_media = {
            attachment["rawBlockDigest"]
            for occurrence_id in root_occurrences
            for attachment in self.occurrence(occurrence_id)["representation"]["attachmentReferences"]
            if attachment["availability"] != "embedded-in-raw-source"
        }
        if not set(unavailable_media_refs) <= known_unavailable_media:
            raise MemoryIntegrityError(
                "memory_recollection_media_invalid",
                "unavailable media references must resolve inside packet coverage",
                status=409,
            )

        provider_request = {
            "schemaVersion": RECOLLECTION_REQUEST_VERSION,
            "inheritancePacketId": packet["packetId"],
            "executionId": execution_id,
            "promptRevision": prompt_revision,
            "purpose": purpose,
            "identity": {
                "agentIdentityId": agent_identity_id,
                "characterInstanceId": character_instance_id,
            },
            "scope": packet["content"]["scope"],
            "inheritancePacket": {
                "recordDigest": packet["recordDigest"],
                "content": packet["content"],
                "omissions": packet["omissions"],
            },
            "evidenceCapsuleIds": capsule_ids,
            "evidenceCapsules": capsules,
            "conflictRefs": conflict_refs,
            "uncertaintyRefs": uncertainty_refs,
            "perspectiveBeliefs": beliefs,
            "unavailableMediaRefs": unavailable_media_refs,
            "authority": {
                "candidateOnly": True,
                "autobiographicalFact": False,
                "structuredTruth": False,
                "acceptedCanon": False,
                "stateMutationAllowed": False,
                "toolAuthorityGranted": False,
                "externalMutationAllowed": False,
            },
        }
        if SECRET_PATTERN.search(recollection_model_prompt(provider_request)):
            raise MemoryIntegrityError("memory_recollection_secret_detected", "recollection input contains credential-shaped material", status=409)
        generation_identity = {
            "requestDigest": recollection_digest_json(provider_request),
            "providerId": provider_id,
            "modelId": model_id,
            "expectedModelRevision": expected_model_revision,
        }
        generation_id = f"generated-recollection-{_digest(generation_identity)[:24]}"
        prior = self.db.one(
            "SELECT record_json FROM memory_generated_recollections WHERE generation_id=?",
            (generation_id,),
        )
        if prior:
            return {**json_load(prior["record_json"], {}), "idempotentReplay": True}
        try:
            invocation = provider_registry.invoke_generated_recollection(
                provider_id,
                provider_request,
                model_id=model_id,
            )
            result = validate_recollection_result(invocation["result"], provider_request)
        except (ProviderRuntimeError, RecollectionContractError) as error:
            code = error.code if isinstance(error, ProviderRuntimeError) else "generated_recollection_contract_invalid"
            safe_detail = str(error) if code == "generated_recollection_contract_invalid" else code
            raise MemoryIntegrityError(
                "memory_recollection_unavailable",
                f"recollection generation failed closed ({safe_detail})",
                status=503,
            ) from error
        provenance = invocation["executionProvenance"]
        if provenance["modelVersion"] != expected_model_revision:
            raise MemoryIntegrityError(
                "memory_recollection_model_revision_mismatch",
                "recollection provider result does not match the expected model revision",
                status=409,
            )
        if provenance.get("liveExecuted") is not True:
            raise MemoryIntegrityError("memory_recollection_not_live", "recollection was not executed by a live provider", status=409)
        serialized_result = json_dump(result)
        if SECRET_PATTERN.search(serialized_result):
            raise MemoryIntegrityError("memory_recollection_secret_detected", "recollection output contains credential-shaped material", status=409)

        artifact = self.append_artifact({
            "lens": "generated-recollection",
            "sourceOccurrenceIds": list(dict.fromkeys(capsule_occurrences)),
            "childArtifactIds": [],
            "summary": result["firstPersonText"] or "The model abstained from generating a recollection.",
            "assertions": [{
                "subject": character_instance_id,
                "content": claim["content"],
                "assertionType": "generated-recollection-" + claim["epistemicStatus"],
                "speaker": character_instance_id,
                "evidenceStatus": "contradicted" if claim["truthStatus"] == "contradicted" else "inferred",
                "evidenceRefs": claim["evidenceCapsuleIds"],
                "conflictRefs": claim["constraintRefs"],
                "sourceTime": None,
                "validityTime": None,
                "realm": packet["content"]["scope"]["realm"],
                "timeline": packet["content"]["scope"]["timeline"],
                "authorityScope": "candidate-generated-recollection-only",
            } for claim in result["claims"]],
            "unresolvedIssues": [
                *result["omissions"],
                *[f"Unavailable media not interpreted: {item}" for item in result["unavailableMediaRefs"]],
            ],
            "omissionMap": packet["omissions"] and [json_dump(item) for item in packet["omissions"]] or [],
            "evidenceCapsuleIds": capsule_ids,
            "operationalStateRefs": [packet["content"]["structuredState"]["stateId"]],
            "provenance": {
                "actorId": f"model:generated-recollection:{character_instance_id}",
                "providerId": provenance["providerId"],
                "modelRevision": provenance["modelVersion"],
                "executionId": execution_id,
                "promptRevision": prompt_revision,
                "generatedAt": provenance["completedAt"],
                "liveExecuted": True,
            },
            "accessPolicy": "local-private",
        })
        identity = {
            "schemaVersion": GENERATED_RECOLLECTION_VERSION,
            "owner": "hapa-wisdom-studio-memory",
            "generationId": generation_id,
            "inheritancePacketId": packet["packetId"],
            "artifactId": artifact["artifactId"],
            "requestDigest": generation_identity["requestDigest"],
            "invocation": invocation,
            "result": result,
            "classification": {
                "candidateLayer": "generated-recollection",
                "structuredTruth": False,
                "acceptedCanon": False,
                "autobiographicalFact": False,
            },
            "authority": {
                "candidateOnly": True,
                "stateMutation": False,
                "canonMutation": False,
                "manuscriptMutation": False,
                "toolAuthorityGranted": False,
                "externalPublication": False,
                "humanReviewRequired": True,
            },
        }
        record = {**identity, "createdAt": utc_now()}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO memory_generated_recollections VALUES (?,?,?,?,?,?)",
                (
                    generation_id, packet["packetId"], artifact["artifactId"],
                    json_dump(record), record["recordDigest"], record["createdAt"],
                ),
            )
            self.db.append_event(
                "memory.generated-recollection-appended",
                "generated-recollection",
                generation_id,
                {
                    "recordDigest": record["recordDigest"],
                    "artifactId": artifact["artifactId"],
                    "packetId": packet["packetId"],
                    "modelRevision": expected_model_revision,
                    "disposition": result["disposition"],
                },
                actor_id=execution_id,
                correlation_id=packet["packetId"],
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def compile_orientation_packet(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {
                "rootArtifactId", "selectedArtifactIds", "agentIdentityId", "characterInstanceId",
                "modelRevision", "timeline", "knowledgeCutoff", "canonSnapshotRef", "currentGoals",
                "openLoops", "protectedTraits", "voiceExemplarRefs", "policyScope", "maxUtf8Bytes",
            },
        )
        root = self._artifact(_text(value["rootArtifactId"], "request.rootArtifactId", 200))
        selected_ids = _text_list(value["selectedArtifactIds"], "request.selectedArtifactIds", 200)
        selected = [self._artifact(identifier) for identifier in selected_ids]
        max_bytes = value["maxUtf8Bytes"]
        if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or not 1024 <= max_bytes <= 1_000_000:
            raise MemoryIntegrityError("memory_contract_invalid", "request.maxUtf8Bytes is outside 1024..1000000", status=400)
        base = {
            "schemaVersion": PACKET_VERSION,
            "packetKind": "orientation-only",
            "identityRevision": _text(value["agentIdentityId"], "request.agentIdentityId", 500),
            "agentIdentityId": value["agentIdentityId"],
            "characterInstanceId": _text(value["characterInstanceId"], "request.characterInstanceId", 500),
            "modelRevision": _text(value["modelRevision"], "request.modelRevision", 500),
            "executionId": None,
            "timeline": _text(value["timeline"], "request.timeline", 500),
            "knowledgeCutoff": _text(value["knowledgeCutoff"], "request.knowledgeCutoff", 500),
            "structuredMemoryRoot": root["artifactId"],
            "structuredMemoryRootDigest": root["recordDigest"],
            "canonSnapshotRef": _text(value["canonSnapshotRef"], "request.canonSnapshotRef", 500),
            "currentGoals": _text_list(value["currentGoals"], "request.currentGoals", 2000),
            "openLoops": _text_list(value["openLoops"], "request.openLoops", 2000),
            "protectedTraits": _text_list(value["protectedTraits"], "request.protectedTraits", 2000),
            "voiceExemplarRefs": _text_list(value["voiceExemplarRefs"], "request.voiceExemplarRefs", 500),
            "retrievalCapabilities": ["memory-query", "memory-expand", "resolve-evidence"],
            "policyScope": _text(value["policyScope"], "request.policyScope", 1000),
            "coverage": {"selectedArtifactCount": 0, "requestedArtifactCount": len(selected)},
            "staleness": "not-evaluated",
            "compilerVersion": "hapa.orientation-compiler.v1",
            "budget": {
                "metric": "utf8-bytes",
                "maximum": max_bytes,
                "used": 0,
                "modelTokenBudgetVerified": False,
            },
            "omissions": [],
            "artifacts": [],
            "provenance": {"rootArtifactId": root["artifactId"], "rootRecordDigest": root["recordDigest"]},
            "authority": {
                "proposalOnly": True,
                "canonMutationAllowed": False,
                "acceptedHeadMutationAllowed": False,
                "structuredStateMutationAllowed": False,
            },
        }
        for artifact in selected:
            candidate = {**base, "artifacts": base["artifacts"] + [artifact]}
            candidate["coverage"] = {**base["coverage"], "selectedArtifactCount": len(candidate["artifacts"])}
            used = len(json_dump(candidate).encode("utf-8"))
            if used > max_bytes:
                base["omissions"].append({"artifactId": artifact["artifactId"], "reason": "utf8-byte-budget"})
            else:
                base = candidate
        base["coverage"]["selectedArtifactCount"] = len(base["artifacts"])
        created_at = utc_now()
        while True:
            # The fixed-width digest placeholder makes this the exact UTF-8 size
            # of the stored record rather than an estimate of only its body.
            base["budget"]["used"] = 0
            while True:
                identity = _copy(base)
                packet_id = f"context-packet-{_digest(identity)[:24]}"
                sized = {
                    **identity,
                    "packetId": packet_id,
                    "createdAt": created_at,
                    "recordDigest": "0" * 64,
                }
                used = len(json_dump(sized).encode("utf-8"))
                if base["budget"]["used"] == used:
                    break
                base["budget"]["used"] = used
            if used <= max_bytes:
                break
            if not base["artifacts"]:
                raise MemoryIntegrityError(
                    "budget_insufficient",
                    "required identity and root fields exceed the orientation budget",
                    status=409,
                )
            removed = base["artifacts"].pop()
            base["omissions"].append({
                "artifactId": removed["artifactId"],
                "reason": "utf8-byte-budget-with-envelope",
            })
            base["coverage"]["selectedArtifactCount"] = len(base["artifacts"])
        identity = _copy(base)
        packet_id = f"context-packet-{_digest(identity)[:24]}"
        record = {**identity, "packetId": packet_id, "createdAt": created_at}
        record["recordDigest"] = _digest(record)
        with self.db.transaction() as connection:
            prior = connection.execute("SELECT record_json FROM memory_packets WHERE packet_id=?", (packet_id,)).fetchone()
            if prior:
                return {**json_load(prior[0], {}), "idempotentReplay": True}
            connection.execute(
                "INSERT INTO memory_packets VALUES (?,?,?,?,?,?)",
                (packet_id, record["packetKind"], root["artifactId"], json_dump(record), record["recordDigest"], record["createdAt"]),
            )
            self.db.append_event(
                "memory.orientation-packet-compiled",
                "context-packet-manifest",
                packet_id,
                {"recordDigest": record["recordDigest"], "rootArtifactId": root["artifactId"], "byteCount": record["budget"]["used"]},
                actor_id="system:memory-context-compiler",
                correlation_id=root["artifactId"],
                connection=connection,
            )
        return {**record, "idempotentReplay": False}

    def replay(self) -> dict[str, Any]:
        failures: list[dict[str, str]] = []
        checks = (
            ("memory_imports", "import_id"),
            ("memory_occurrences", "occurrence_id"),
            ("memory_occurrence_representations", "representation_id"),
            ("memory_evidence_capsules", "capsule_id"),
            ("memory_assertion_reconciliations", "reconciliation_id"),
            ("memory_artifacts", "artifact_id"),
            ("memory_role_receipts", "receipt_id"),
            ("memory_role_qualifications", "qualification_id"),
            ("memory_structured_states", "state_id"),
            ("memory_compaction_manifests", "manifest_id"),
            ("memory_compaction_nodes", "node_id"),
            ("memory_compaction_invalidations", "invalidation_id"),
            ("memory_compaction_retrieval_evaluations", "evaluation_id"),
            ("memory_inheritance_packets", "packet_id"),
            ("memory_generated_recollections", "generation_id"),
            ("memory_packets", "packet_id"),
        )
        counts: dict[str, int] = {}
        for table, identity in checks:
            rows = self.db.all(f"SELECT {identity},record_json,record_digest FROM {table}")
            counts[table] = len(rows)
            for row in rows:
                record = json_load(row["record_json"], {})
                stored = record.pop("recordDigest", None)
                if stored != row["record_digest"] or _digest(record) != stored:
                    failures.append({"table": table, "id": row[identity], "reason": "record-digest-drift"})
        orphan_witnesses = self.db.one(
            """SELECT count(*) AS n FROM memory_occurrence_witnesses w
               JOIN memory_imports i ON i.import_id=w.import_id
               LEFT JOIN memory_witness_representations wr ON wr.witness_id=w.witness_id
               WHERE i.parser_version=? AND wr.witness_id IS NULL""",
            (PARSER_VERSION,),
        )
        orphan_representations = self.db.one(
            """SELECT count(*) AS n FROM memory_witness_representations wr
               LEFT JOIN memory_occurrence_representations r
               ON r.representation_id=wr.representation_id
               WHERE r.representation_id IS NULL"""
        )
        counts["memory_occurrence_witnesses"] = self.db.one(
            "SELECT count(*) AS n FROM memory_occurrence_witnesses"
        )["n"]
        counts["memory_witness_representations"] = self.db.one(
            "SELECT count(*) AS n FROM memory_witness_representations"
        )["n"]
        if orphan_witnesses and orphan_witnesses["n"]:
            failures.append({"table": "memory_occurrence_witnesses", "id": "*", "reason": "representation-link-missing"})
        if orphan_representations and orphan_representations["n"]:
            failures.append({"table": "memory_witness_representations", "id": "*", "reason": "representation-missing"})
        return {
            "schemaVersion": "hapa.memory-replay.v1",
            "ok": not failures,
            "counts": counts,
            "failures": failures,
            "checkedAt": utc_now(),
        }


__all__ = [
    "ASSERTION_RECONCILIATION_VERSION",
    "ARTIFACT_VERSION",
    "CAPSULE_VERSION",
    "IMPORT_VERSION",
    "MemoryIntegrityError",
    "MemoryStore",
    "OCCURRENCE_VERSION",
    "PACKET_VERSION",
]
