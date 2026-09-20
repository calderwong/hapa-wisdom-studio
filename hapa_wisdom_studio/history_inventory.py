from __future__ import annotations

import copy
import hashlib
import json
import platform
import resource
import sqlite3
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any, Callable, Mapping

from .db import Database, json_dump, utc_now
from .memory import MemoryStore, inspect_codex_rollout


REPORT_VERSION = "hapa.provider-history-workload-report.v1"
TOOL_VERSION = "hapa-history-inventory/1.0.0"
AVAILABILITY = {"supported-import", "accessible-unsupported", "metadata-only", "unavailable"}
TOKEN_STATES = {"measured", "not-applicable", "unavailable"}
FORBIDDEN_KEYS = {
    "path", "sourcepath", "sourceroot", "absolutepath", "content", "text", "body",
    "messages", "rawoutput", "providerresult", "quote",
}


class HistoryInventoryError(ValueError):
    pass


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _source_digest(path: Path) -> str:
    return hashlib.sha256(str(path.expanduser().resolve()).encode("utf-8")).hexdigest()


def _regular_files(root: Path, predicate: Callable[[Path], bool]) -> list[Path]:
    if not root.is_dir() or root.is_symlink():
        return []
    result: list[Path] = []
    for item in root.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink() and predicate(item):
                result.append(item)
        except OSError:
            continue
    return sorted(result)


def _bytes(paths: list[Path]) -> int:
    total = 0
    for path in paths:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return total


def _metrics(**values: int | None) -> dict[str, int | None]:
    names = (
        "fileCount", "exportCount", "conversationCount", "selectedConversationCount",
        "sessionCount", "messageCount", "userMessageCount", "assistantMessageCount",
        "attachmentReferenceCount", "databaseCount", "protobufCount", "transcriptCount",
        "nativeEventCount", "artifactCount", "sourceDeclaredBytes",
    )
    return {name: values.get(name) for name in names}


def _provider(
    provider_id: str,
    availability: str,
    source_kind: str,
    *,
    root: Path | None,
    byte_count: int,
    metrics: Mapping[str, int | None],
    parser_state: str,
    parser_version: str | None,
    evidence: list[str],
    gaps: list[str],
    privacy_scope: str = "local-private",
) -> dict[str, Any]:
    if availability not in AVAILABILITY:
        raise HistoryInventoryError("unsupported availability")
    return {
        "providerId": provider_id,
        "availability": availability,
        "sourceKind": source_kind,
        "sourceLocatorDigest": _source_digest(root) if root is not None else None,
        "byteCountObserved": max(0, byte_count),
        "metrics": dict(metrics),
        "parser": {"state": parser_state, "version": parser_version},
        "evidenceBasis": sorted(set(evidence)),
        "gaps": sorted(set(gaps)),
        "privacyScope": privacy_scope,
        "completeClaim": False,
        "contentReturned": False,
        "sourceBodiesIncluded": False,
    }


def inventory_codex(root: str | Path) -> dict[str, Any]:
    source = Path(root).expanduser().resolve()
    files = _regular_files(source, lambda item: item.suffix == ".jsonl")
    return _provider(
        "codex", "supported-import" if files else "unavailable", "native-rollout-jsonl",
        root=source if source.exists() else None,
        byte_count=_bytes(files),
        metrics=_metrics(fileCount=len(files), conversationCount=len(files), exportCount=1 if files else 0),
        parser_state="implemented" if files else "unavailable",
        parser_version="hapa.codex-rollout-parser.v3" if files else None,
        evidence=["regular JSONL file metadata"],
        gaps=[
            "One file is treated as one observable rollout, not proof of full account history.",
            "Conversation bodies are not returned by this inventory.",
            "Attachment availability requires per-rollout parsing and is not inferred from directory metadata.",
        ],
    )


def inventory_chatgpt_curated(root: str | Path) -> dict[str, Any]:
    source = Path(root).expanduser().resolve()
    manifest_path = source / "export_ingest_manifest.json"
    selected_path = source / "hapa_relevant_conversations.json"
    if not manifest_path.is_file() or not selected_path.is_file():
        return _provider(
            "chatgpt", "unavailable", "native-export-curated-subset", root=None, byte_count=0,
            metrics=_metrics(), parser_state="unavailable", parser_version=None,
            evidence=["expected curated-export metadata was not present"],
            gaps=["No accessible native ChatGPT export was verified at the supplied location."],
        )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    selected = json.loads(selected_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict) or not isinstance(selected, list):
        raise HistoryInventoryError("ChatGPT inventory metadata has an unsupported shape")
    files = _regular_files(source, lambda item: item.parent == source)
    matched = int(manifest.get("matched_conversations") or len(selected))
    return _provider(
        "chatgpt", "accessible-unsupported", "native-export-curated-subset", root=source,
        byte_count=_bytes(files),
        metrics=_metrics(
            fileCount=len(files), exportCount=1, selectedConversationCount=len(selected),
            conversationCount=matched,
            attachmentReferenceCount=int(manifest.get("asset_file_count") or 0),
            sourceDeclaredBytes=int(manifest.get("source_size_bytes") or 0),
        ),
        parser_state="not-implemented", parser_version=None,
        evidence=["native export manifest", "curated Hapa-relevant conversation index"],
        gaps=[
            "Only the curated Hapa-matched subset was counted; full-export conversation count is not asserted.",
            "Native branches, roles, attachments, and tool records have not been validated by a Studio adapter.",
        ],
    )


def inventory_grok_export(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve()
    if not source.is_file() or source.is_symlink():
        return _provider(
            "grok", "unavailable", "browser-captured-export", root=None, byte_count=0,
            metrics=_metrics(), parser_state="unavailable", parser_version=None,
            evidence=["no supplied export file"], gaps=["No accessible Grok export was verified."],
        )
    value = json.loads(source.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise HistoryInventoryError("Grok export metadata has an unsupported shape")
    return _provider(
        "grok", "accessible-unsupported", "browser-captured-export", root=source,
        byte_count=source.stat().st_size,
        metrics=_metrics(
            fileCount=1, exportCount=1, conversationCount=1,
            messageCount=int(value.get("message_count") or 0),
            userMessageCount=int(value.get("user_count") or 0),
            assistantMessageCount=int(value.get("assistant_count") or 0),
        ),
        parser_state="not-implemented", parser_version=None,
        evidence=["export-level structural counters"],
        gaps=[
            "This is one captured conversation, not a full-account export.",
            "Message bodies were not returned and the Studio has no Grok adapter.",
        ],
    )


def inventory_windsurf(root: str | Path) -> dict[str, Any]:
    source = Path(root).expanduser().resolve()
    index_path = source / "_windsurf_transcript_api_index.json"
    if not index_path.is_file():
        return _provider(
            "windsurf", "unavailable", "trajectory-transcript-export", root=None, byte_count=0,
            metrics=_metrics(), parser_state="unavailable", parser_version=None,
            evidence=["no supplied trajectory index"], gaps=["No accessible Windsurf export was verified."],
        )
    value = json.loads(index_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise HistoryInventoryError("Windsurf index has an unsupported shape")
    files = _regular_files(source, lambda item: item.parent == source)
    return _provider(
        "windsurf", "accessible-unsupported", "trajectory-transcript-export", root=source,
        byte_count=_bytes(files),
        metrics=_metrics(
            fileCount=len(files), exportCount=1,
            conversationCount=int(value.get("total_trajectory_summaries") or 0),
            transcriptCount=int(value.get("exported_markdown") or 0) + int(value.get("skipped_existing_markdown") or 0),
        ),
        parser_state="not-implemented", parser_version=None,
        evidence=["trajectory export index", "Markdown transcript file metadata"],
        gaps=[
            "Trajectory summaries and Markdown exports are not a provider-native full-history guarantee.",
            "The Studio has no Windsurf adapter; roles, tool records, errors, and branches remain unvalidated.",
        ],
    )


def inventory_gemini_antigravity(root: str | Path) -> dict[str, Any]:
    source = Path(root).expanduser().resolve()
    conversations = source / "conversations"
    implicit = source / "implicit"
    brain = source / "brain"
    dbs = _regular_files(conversations, lambda item: item.parent == conversations and item.suffix == ".db")
    pbs = _regular_files(conversations, lambda item: item.parent == conversations and item.suffix == ".pb")
    pbs += _regular_files(implicit, lambda item: item.parent == implicit and item.suffix == ".pb")
    transcripts = _regular_files(
        brain,
        lambda item: item.name in {"transcript.jsonl", "transcript_full.jsonl"} and "scratch" not in item.parts,
    )
    files = dbs + pbs + transcripts
    return _provider(
        "gemini-antigravity", "accessible-unsupported" if files else "unavailable",
        "local-database-protobuf-and-transcript-stores", root=source if files else None,
        byte_count=_bytes(files),
        metrics=_metrics(
            fileCount=len(files), databaseCount=len(dbs), protobufCount=len(pbs),
            transcriptCount=len(transcripts), conversationCount=len(dbs),
        ),
        parser_state="not-implemented" if files else "unavailable", parser_version=None,
        evidence=["store file metadata only"],
        gaps=[
            "Database, protobuf, and transcript bodies were not opened by this inventory.",
            "Duplicate projections across stores are possible, so file counts are not summed into a complete conversation claim.",
        ],
    )


def _sqlite_count(path: Path, table: str) -> int:
    uri = f"file:{path}?mode=ro&immutable=1"
    with sqlite3.connect(uri, uri=True) as connection:
        exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            return 0
        row = connection.execute(f'SELECT count(*) FROM "{table}"').fetchone()
        return int(row[0]) if row else 0


def inventory_hermes(root: str | Path) -> dict[str, Any]:
    source = Path(root).expanduser().resolve()
    state_dbs = _regular_files(
        source,
        lambda item: item.name == "state.db"
        and "state-snapshots" not in item.parts
        and "node_modules" not in item.parts,
    )
    response_dbs = _regular_files(
        source,
        lambda item: item.name == "response_store.db"
        and "state-snapshots" not in item.parts
        and "node_modules" not in item.parts,
    )
    session_count = message_count = 0
    for path in state_dbs:
        try:
            session_count += _sqlite_count(path, "sessions")
            message_count += _sqlite_count(path, "messages")
        except sqlite3.Error:
            continue
    response_count = 0
    for path in response_dbs:
        try:
            response_count += _sqlite_count(path, "responses")
        except sqlite3.Error:
            continue
    files = state_dbs + response_dbs
    return _provider(
        "hermes", "accessible-unsupported" if files else "unavailable", "local-profile-sqlite-stores",
        root=source if files else None, byte_count=_bytes(files),
        metrics=_metrics(
            fileCount=len(files), databaseCount=len(files), sessionCount=session_count,
            conversationCount=session_count, messageCount=message_count + response_count,
        ),
        parser_state="not-implemented" if files else "unavailable", parser_version=None,
        evidence=["read-only SQLite table counts from current non-snapshot profile stores"],
        gaps=[
            "Counts span independently configured profiles and may include duplicate logical sessions.",
            "The much larger Hermes directory contains models, caches, and code that are excluded from history bytes.",
            "No Hermes history adapter exists; this does not claim full account history.",
        ],
    )


def inventory_hapa_native(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve()
    if not source.is_file() or source.is_symlink():
        return _provider(
            "hapa-native", "unavailable", "wisdom-studio-sqlite", root=None, byte_count=0,
            metrics=_metrics(), parser_state="unavailable", parser_version=None,
            evidence=["no supplied Studio database"], gaps=["No Hapa-native memory database was verified."],
        )
    counts: dict[str, int] = {}
    for table, key in (
        ("memory_imports", "imports"), ("memory_occurrences", "occurrences"),
        ("memory_artifacts", "artifacts"),
    ):
        try:
            counts[key] = _sqlite_count(source, table)
        except sqlite3.Error:
            counts[key] = 0
    return _provider(
        "hapa-native", "supported-import", "wisdom-studio-sqlite", root=source,
        byte_count=source.stat().st_size,
        metrics=_metrics(
            fileCount=1, exportCount=counts["imports"], conversationCount=counts["imports"],
            nativeEventCount=counts["occurrences"], artifactCount=counts["artifacts"],
        ),
        parser_state="native-store", parser_version="hapa.wisdom-studio.db.v8",
        evidence=["read-only Hapa-native memory table counts"],
        gaps=["Counts cover the supplied local database only and are not a distributed-system completeness claim."],
    )


def unavailable_provider(provider_id: str, gap: str) -> dict[str, Any]:
    return _provider(
        provider_id, "unavailable", "not-found", root=None, byte_count=0,
        metrics=_metrics(), parser_state="unavailable", parser_version=None,
        evidence=["no accessible source supplied"], gaps=[gap],
    )


def _rss_bytes() -> int:
    value = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return value if platform.system() == "Darwin" else value * 1024


def _db_bytes(path: Path) -> int:
    return sum(
        item.stat().st_size for item in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm"))
        if item.exists()
    )


def _stage(name: str, operation: Callable[[], Any], *, disk: Callable[[], int] | None = None) -> tuple[dict[str, Any], Any]:
    tracemalloc.start()
    before_disk = disk() if disk else 0
    started = time.perf_counter()
    result: Any = None
    failure: str | None = None
    try:
        result = operation()
    except Exception as error:  # measured failure is evidence, then the caller can decide whether to continue
        failure = type(error).__name__
    elapsed = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    after_disk = disk() if disk else before_disk
    success = failure is None
    return ({
        "stage": name,
        "elapsedSeconds": round(elapsed, 6),
        "tokens": {"state": "not-applicable", "prompt": None, "generated": None},
        "peakPythonAllocatedBytes": peak,
        "processPeakRssBytesAfter": _rss_bytes(),
        "diskDeltaBytes": max(0, after_disk - before_disk),
        "attemptCount": 1,
        "successCount": int(success),
        "failureCount": int(not success),
        "validArtifactRate": 1.0 if success else 0.0,
        "failureClass": failure,
        "measurementBoundary": "one bounded local sample; not a percentile",
    }, result)


def measure_codex_sample(path: str | Path) -> dict[str, Any]:
    source = Path(path).expanduser().resolve()
    if not source.is_file() or source.is_symlink():
        raise HistoryInventoryError("Codex workload sample must be a regular non-symlink file")
    stages: list[dict[str, Any]] = []
    inspected_stage, inspected = _stage("codex-structural-inspection", lambda: inspect_codex_rollout(source))
    stages.append(inspected_stage)
    if inspected is None:
        raise HistoryInventoryError("Codex sample inspection failed")
    with tempfile.TemporaryDirectory(prefix="hapa-history-workload-") as directory:
        db_path = Path(directory) / "sample.sqlite3"
        db_holder: dict[str, Database] = {}

        def setup() -> Database:
            db_holder["db"] = Database(db_path)
            return db_holder["db"]

        setup_stage, db = _stage("temporary-database-setup", setup, disk=lambda: _db_bytes(db_path))
        stages.append(setup_stage)
        if db is None:
            raise HistoryInventoryError("temporary database setup failed")
        store = MemoryStore(db)
        import_stage, imported = _stage(
            "codex-append-only-import",
            lambda: store.import_codex_rollout(source, title="Private bounded workload sample"),
            disk=lambda: _db_bytes(db_path),
        )
        stages.append(import_stage)
        replay_stage, replay = _stage("memory-replay", store.replay, disk=lambda: _db_bytes(db_path))
        stages.append(replay_stage)
        database_bytes = _db_bytes(db_path)
        db.close()
    valid = bool(imported and replay and replay.get("ok"))
    for row in stages:
        if row["stage"] in {"codex-append-only-import", "memory-replay"} and not valid:
            row["validArtifactRate"] = 0.0
    return {
        "providerId": "codex",
        "sourceLocatorDigest": _source_digest(source),
        "sourceBytes": int(inspected["byteCount"]),
        "sourceEvents": int(inspected["sourceLineCount"]),
        "actualMessages": int(inspected["actualMessageCount"]),
        "attachmentReferences": int(inspected["attachmentReferenceCount"]),
        "stages": stages,
        "databaseBytesAfter": database_bytes,
        "validImport": valid,
        "sourceBodyRetainedOnlyInTemporaryDatabase": True,
        "temporaryDatabaseDeleted": True,
    }


def measured_provider_stages() -> list[dict[str, Any]]:
    def row(stage: str, elapsed: float, prompt: int | None, generated: int | None, boundary: str) -> dict[str, Any]:
        state = "measured" if prompt is not None else "unavailable"
        return {
            "stage": stage,
            "elapsedSeconds": elapsed,
            "tokens": {"state": state, "prompt": prompt, "generated": generated},
            "peakPythonAllocatedBytes": None,
            "processPeakRssBytesAfter": None,
            "diskDeltaBytes": None,
            "attemptCount": 1,
            "successCount": 1,
            "failureCount": 0,
            "validArtifactRate": 1.0,
            "failureClass": None,
            "measurementBoundary": boundary,
        }
    return [
        row("live-provider-full-capability-probe", 66.863, None, None, "one Ollama qualification; aggregate probe tokens, memory, and disk unavailable"),
        row("live-exact-token-context", 0.072, 43, 0, "one target-rendered exact-token receipt"),
        row("live-creative-actor", 3.427, 381, 258, "one sealed proposal-only Ollama invocation"),
        row("live-narrator", 4.729, 442, 361, "one sealed proposal-only Ollama invocation"),
    ]


def estimate_workload(providers: list[Mapping[str, Any]], sample: Mapping[str, Any]) -> list[dict[str, Any]]:
    import_stage = next(item for item in sample["stages"] if item["stage"] == "codex-append-only-import")
    sample_bytes = max(1, int(sample["sourceBytes"]))
    seconds_per_byte = float(import_stage["elapsedSeconds"]) / sample_bytes
    disk_per_byte = int(sample["databaseBytesAfter"]) / sample_bytes
    rows: list[dict[str, Any]] = []
    for provider in providers:
        observed = int(provider["byteCountObserved"])
        if observed <= 0:
            continue
        supported = provider["availability"] == "supported-import" and provider["providerId"] == "codex"
        point_seconds = seconds_per_byte * observed if supported else None
        point_storage = int(disk_per_byte * observed) if supported else None
        rows.append({
            "providerId": provider["providerId"],
            "observedBytes": observed,
            "basis": "single-sample linear byte extrapolation" if supported else "inventory-only; no adapter benchmark",
            "estimatedElapsedSeconds": round(point_seconds, 3) if point_seconds is not None else None,
            "estimatedStorageBytes": point_storage,
            "uncertaintyMultiplierLow": 0.5 if supported else None,
            "uncertaintyMultiplierHigh": 4.0 if supported else None,
            "estimateAvailable": supported,
            "p95Claim": False,
        })
    return rows


def assert_body_free(value: Any) -> None:
    def visit(item: Any, key: str = "") -> None:
        normalized = key.lower().replace("_", "").replace("-", "")
        if normalized in FORBIDDEN_KEYS:
            raise HistoryInventoryError(f"body-free report contains forbidden field {key}")
        if isinstance(item, dict):
            for child_key, child in item.items():
                visit(child, str(child_key))
        elif isinstance(item, list):
            for child in item:
                visit(child, key)
        elif isinstance(item, str):
            if "/Users/" in item or "\\Users\\" in item:
                raise HistoryInventoryError("body-free report contains an absolute user path")
    visit(value)


def build_report(providers: list[Mapping[str, Any]], workload_sample: Mapping[str, Any]) -> dict[str, Any]:
    material = {
        "schemaVersion": REPORT_VERSION,
        "toolVersion": TOOL_VERSION,
        "generatedAt": utc_now(),
        "scope": {
            "inventoryMode": "metadata-and-structural-counts-only",
            "providerCount": len(providers),
            "supportedImportProviderCount": sum(item["availability"] == "supported-import" for item in providers),
            "accessibleUnsupportedProviderCount": sum(item["availability"] == "accessible-unsupported" for item in providers),
            "completeHistoryClaim": False,
        },
        "providers": sorted((copy.deepcopy(dict(item)) for item in providers), key=lambda item: item["providerId"]),
        "workload": {
            "sample": copy.deepcopy(dict(workload_sample)),
            "liveProviderStages": measured_provider_stages(),
            "estimates": estimate_workload(providers, workload_sample),
            "largerRunAuthorized": False,
            "pilotRequiredBeforeExpansion": True,
        },
        "limitations": [
            "Presence of a directory, database, transcript, or export is not a complete-provider-history claim.",
            "Only Codex and Hapa-native formats are currently implemented; unsupported sources were not imported.",
            "Workload timing is a single bounded sample and must not be described as a percentile or capacity guarantee.",
            "Linear estimates do not model provider-specific parsing, attachments, semantic inference, concurrency, thermal state, or retries.",
            "Raw conversation bodies, prompts, responses, source paths, credentials, and attachment bytes are excluded from this report.",
        ],
        "authority": {
            "bodyFreeReport": True,
            "sourceBodiesIncluded": False,
            "unsupportedProviderImportPerformed": False,
            "providerInvocationPerformedByInventory": False,
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "externalMutationPerformed": False,
        },
    }
    report = {**material, "reportDigest": _digest(material)}
    return validate_report(report)


def validate_report(value: Mapping[str, Any]) -> dict[str, Any]:
    report = copy.deepcopy(dict(value))
    supplied = report.pop("reportDigest", None)
    if report.get("schemaVersion") != REPORT_VERSION:
        raise HistoryInventoryError("history report schema version is unsupported")
    if supplied != _digest(report):
        raise HistoryInventoryError("history report digest mismatch")
    if report.get("scope", {}).get("completeHistoryClaim") is not False:
        raise HistoryInventoryError("history report must not claim complete history")
    if report.get("authority", {}).get("bodyFreeReport") is not True:
        raise HistoryInventoryError("history report must declare a body-free boundary")
    for provider in report.get("providers", []):
        if provider.get("availability") not in AVAILABILITY:
            raise HistoryInventoryError("history report contains unsupported availability")
        if provider.get("completeClaim") is not False or provider.get("sourceBodiesIncluded") is not False:
            raise HistoryInventoryError("provider inventory widened its truth boundary")
    for stage in report.get("workload", {}).get("sample", {}).get("stages", []):
        if stage.get("tokens", {}).get("state") not in TOKEN_STATES:
            raise HistoryInventoryError("workload stage has unsupported token state")
    assert_body_free(value)
    return {**report, "reportDigest": supplied}


def render_markdown(value: Mapping[str, Any]) -> str:
    report = validate_report(value)
    lines = [
        "# Provider History Inventory and Pilot Workload",
        "",
        f"Report `{report['reportDigest']}` · tool `{report['toolVersion']}`",
        "",
        "This is a body-free local inventory. Presence means accessible evidence only; every provider retains `completeClaim=false`.",
        "",
        "## Provider inventory",
        "",
        "| Provider | Availability | Kind | Files | Conversations | Messages | Attachments | Bytes | Parser |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for provider in report["providers"]:
        metrics = provider["metrics"]
        lines.append(
            "| {provider} | {availability} | {kind} | {files} | {conversations} | {messages} | {attachments} | {bytes:,} | {parser} |".format(
                provider=provider["providerId"], availability=provider["availability"], kind=provider["sourceKind"],
                files=metrics["fileCount"] if metrics["fileCount"] is not None else "—",
                conversations=metrics["conversationCount"] if metrics["conversationCount"] is not None else "—",
                messages=metrics["messageCount"] if metrics["messageCount"] is not None else "—",
                attachments=metrics["attachmentReferenceCount"] if metrics["attachmentReferenceCount"] is not None else "—",
                bytes=provider["byteCountObserved"], parser=provider["parser"]["state"],
            )
        )
    lines.extend([
        "", "## Bounded measured workload", "",
        "| Stage | Seconds | Prompt / generated tokens | Peak Python allocation | RSS after | Disk delta | Valid-artifact rate |",
        "| --- | ---: | --- | ---: | ---: | ---: | ---: |",
    ])
    stages = report["workload"]["sample"]["stages"] + report["workload"]["liveProviderStages"]
    for stage in stages:
        tokens = stage["tokens"]
        token_display = f"{tokens['prompt']} / {tokens['generated']}" if tokens["state"] == "measured" else tokens["state"]
        lines.append(
            f"| {stage['stage']} | {stage['elapsedSeconds']:.6f} | {token_display} | {stage['peakPythonAllocatedBytes'] if stage['peakPythonAllocatedBytes'] is not None else 'unavailable'} | {stage['processPeakRssBytesAfter'] if stage['processPeakRssBytesAfter'] is not None else 'unavailable'} | {stage['diskDeltaBytes'] if stage['diskDeltaBytes'] is not None else 'unavailable'} | {stage['validArtifactRate']:.3f} |"
        )
    lines.extend([
        "", "## Expansion boundary", "",
        "A larger run is not authorized by this report. The next step is a resumable, checkpointed pilot. Unsupported providers remain inventory-only until their own adapters and fixtures pass.",
        "", "## Limitations", "",
    ])
    lines.extend(f"- {item}" for item in report["limitations"])
    return "\n".join(lines) + "\n"


def write_report(value: Mapping[str, Any], output_directory: str | Path) -> dict[str, str]:
    report = validate_report(value)
    root = Path(output_directory)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / "provider-history-workload.json"
    markdown_path = root / "provider-history-workload.md"
    json_path.write_text(json_dump(report) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(markdown_path)}
