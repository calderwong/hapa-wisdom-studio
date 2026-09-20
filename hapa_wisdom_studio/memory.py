from __future__ import annotations

import copy
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Mapping

from .db import Database, json_dump, json_load, utc_now


IMPORT_VERSION = "hapa.experience-import.v1"
OCCURRENCE_VERSION = "hapa.experience-occurrence.v1"
CAPSULE_VERSION = "hapa.evidence-capsule.v1"
ARTIFACT_VERSION = "hapa.memory-artifact.v1"
PACKET_VERSION = "hapa.context-packet-manifest.v1"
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
            CREATE TABLE IF NOT EXISTS memory_packets (
              packet_id TEXT PRIMARY KEY,
              packet_kind TEXT NOT NULL,
              root_artifact_id TEXT NOT NULL REFERENCES memory_artifacts(artifact_id),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL UNIQUE,
              created_at TEXT NOT NULL
            );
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
            "memory_artifacts",
            "memory_packets",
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

    def _validated_selector(self, value: Any, path: str) -> dict[str, Any]:
        selector = _closed(value, path, {"occurrenceId", "start", "end", "quote"})
        occurrence = self.occurrence(_text(selector["occurrenceId"], f"{path}.occurrenceId", 200))
        start, end = selector["start"], selector["end"]
        if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int):
            raise MemoryIntegrityError("evidence_selector_invalid", f"{path} offsets must be integers", status=400)
        text = occurrence["representation"]["text"]
        quote = _text(selector["quote"], f"{path}.quote", 20_000, allow_empty=True)
        if start < 0 or end < start or end > len(text) or text[start:end] != quote:
            raise MemoryIntegrityError("evidence_selector_invalid", f"{path} does not resolve exactly", status=400)
        return {
            "owner": "hapa-wisdom-studio-memory",
            "nativeObjectId": occurrence["nativeEventId"],
            "occurrenceId": occurrence["occurrenceId"],
            "sourceRevisionDigest": occurrence["recordDigest"],
            "representationId": occurrence["representation"]["representationId"],
            "transformationVersion": occurrence["representation"]["transformationVersion"],
            "selectorType": "TextPositionSelector+TextQuoteSelector",
            "units": "unicode-code-points",
            "start": start,
            "end": end,
            "quote": quote,
            "quoteDigest": _digest_bytes(quote.encode("utf-8")),
            "speaker": occurrence["role"],
            "occurrenceTime": occurrence["sourceTime"],
            "realm": occurrence["realm"],
            "timeline": occurrence["timeline"],
            "availability": "redacted-derived-representation",
            "accessPolicy": "local-private",
            "validationResult": "exact",
        }

    def create_capsule(self, request: Mapping[str, Any]) -> dict[str, Any]:
        value = _closed(
            request,
            "request",
            {"purpose", "evidence", "counterevidence", "realm", "authorityScope", "accessPolicy"},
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
        evidence = [self._validated_selector(item, f"request.evidence[{index}]") for index, item in enumerate(evidence_input)]
        counter = [self._validated_selector(item, f"request.counterevidence[{index}]") for index, item in enumerate(counter_input)]
        snapshot = sorted({item["sourceRevisionDigest"] for item in evidence + counter})
        identity = {
            "schemaVersion": CAPSULE_VERSION,
            "purpose": _text(value["purpose"], "request.purpose", 1000),
            "inputSnapshotDigest": _digest(snapshot),
            "evidence": evidence,
            "counterevidence": counter,
            "realm": realm,
            "authorityScope": _text(value["authorityScope"], "request.authorityScope", 500),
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
                actor_id="system:evidence-sealer",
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
            ("memory_artifacts", "artifact_id"),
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
    "ARTIFACT_VERSION",
    "CAPSULE_VERSION",
    "IMPORT_VERSION",
    "MemoryIntegrityError",
    "MemoryStore",
    "OCCURRENCE_VERSION",
    "PACKET_VERSION",
]
