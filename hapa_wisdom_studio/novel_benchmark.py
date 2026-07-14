from __future__ import annotations

import copy
import gc
import hashlib
import json
import os
import platform
import resource
import sqlite3
import sys
import tempfile
import time
import tracemalloc
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping, TypeVar

from .artifact_store import ContentArtifactStore
from .cards import digest_text
from .db import SCHEMA_VERSION, Database, json_dump, utc_now
from .distillation_service import SemanticDistillationService
from .hierarchy import HierarchyStore
from .incremental_distillation import plan_unit_changes
from .semantic_distiller import DISTILLATION_PROVIDER_RESULT_VERSION
from .story import StoryStudio, word_count


BENCHMARK_SCHEMA_VERSION = "hapa.novel-scale-benchmark-report.v1"
PROFILE_REPORT_VERSION = "hapa.novel-scale-benchmark-profile.v1"
BENCHMARK_SUITE_VERSION = "hapa-novel-scale-benchmark/1.0.0"
GENERATOR_VERSION = "hapa-synthetic-novel-generator/1.0.0"
DATA_CLASSIFICATION = "SYNTHETIC_PUBLIC"
SERIAL_SCALE_WORD_COUNT = 500_000
SCENES_PER_CHAPTER = 20
REPRESENTATIVE_SCENE_COUNT = 5

PHASE_NAMES = (
    "sourceGeneration",
    "databaseSetup",
    "baseImport",
    "baseArtifactSnapshot",
    "hierarchyQuery",
    "fullSemanticPlanning",
    "editGeneration",
    "editImport",
    "targetArtifactSnapshot",
    "incrementalPlanning",
    "representativeReplayRecovery",
)

LIMITATIONS = (
    "The scale corpus is deterministic synthetic text, not an approved real novel or serial.",
    "No real provider, model, Avatar, network service, or literary-quality evaluation is invoked.",
    "Full-scale incremental planning uses a deterministic synthetic prior-result manifest; actual sealed append, reseal, replay, and recovery are measured on a five-Scene integration fixture.",
    "Timing is one cold isolated process per profile, not a statistically powered multi-run distribution.",
    "tracemalloc measures Python allocations; process peak RSS includes interpreter and imported-module overhead and is a high-water mark.",
    "Filesystem, SQLite, Python, CPU scheduling, thermal state, and concurrent system load can change elapsed time and storage allocation.",
    "Passing these budgets establishes local engineering headroom only; it does not certify semantic accuracy, model latency, concurrency, multi-user behavior, or production capacity.",
)

FORBIDDEN_BODY_KEYS = {
    "content",
    "text",
    "sourcetext",
    "writing",
    "context",
    "quote",
    "evidencequote",
    "counterevidencequote",
    "providerresult",
    "rawoutput",
    "absolutepath",
    "hostname",
    "username",
}

T = TypeVar("T")


def _canonical_digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _mib(value: int) -> float:
    return round(value / (1024 * 1024), 3)


def _profile_budgets(
    *,
    total_seconds: float,
    generation_seconds: float,
    import_seconds: float,
    query_seconds: float,
    planning_seconds: float,
    artifact_seconds: float,
    representative_seconds: float,
    traced_memory_bytes: int,
    rss_bytes: int,
    database_bytes: int,
    artifact_bytes: int,
    recompute_fraction: float,
) -> dict[str, Any]:
    return {
        "maxPhaseSeconds": {
            "sourceGeneration": generation_seconds,
            "databaseSetup": 5.0,
            "baseImport": import_seconds,
            "baseArtifactSnapshot": artifact_seconds,
            "hierarchyQuery": query_seconds,
            "fullSemanticPlanning": planning_seconds,
            "editGeneration": generation_seconds,
            "editImport": import_seconds,
            "targetArtifactSnapshot": artifact_seconds,
            "incrementalPlanning": planning_seconds * 2,
            "representativeReplayRecovery": representative_seconds,
        },
        "maxTotalSeconds": total_seconds,
        "maxPeakTracedAllocationBytes": traced_memory_bytes,
        "maxProcessPeakRssBytes": rss_bytes,
        "maxDatabaseBytes": database_bytes,
        "maxArtifactBytes": artifact_bytes,
        "maxDatabaseBytesPerSourceByte": 24.0,
        "maxArtifactBytesPerSourceByte": 2.1,
        "maxIncrementalRecomputedUnits": 3,
        "maxIncrementalWorkFraction": recompute_fraction,
        "minIncrementalReuseFraction": 1.0 - recompute_fraction,
        "requiredRealModelInvocationCount": 0,
        "requiredAcceptedHeadMutationCount": 0,
    }


@dataclass(frozen=True)
class BenchmarkProfile:
    profile_id: str
    label: str
    target_word_count: int
    scene_count: int
    serial_scale: bool
    budgets: Mapping[str, Any]

    @property
    def chapter_count(self) -> int:
        return (self.scene_count + SCENES_PER_CHAPTER - 1) // SCENES_PER_CHAPTER

    @property
    def changed_scene_ordinal(self) -> int:
        return self.scene_count // 2 + 1

    def document(self) -> dict[str, Any]:
        return {
            "profileId": self.profile_id,
            "label": self.label,
            "targetWordCount": self.target_word_count,
            "sceneCount": self.scene_count,
            "chapterCount": self.chapter_count,
            "scenesPerChapter": SCENES_PER_CHAPTER,
            "changedSceneOrdinal": self.changed_scene_ordinal,
            "serialScale": self.serial_scale,
            "budgets": copy.deepcopy(dict(self.budgets)),
        }


OFFICIAL_PROFILES: dict[str, BenchmarkProfile] = {
    "novel-50k": BenchmarkProfile(
        "novel-50k",
        "Standard 50k-word novel",
        50_000,
        500,
        False,
        _profile_budgets(
            total_seconds=20.0,
            generation_seconds=1.0,
            import_seconds=5.0,
            query_seconds=3.0,
            planning_seconds=3.0,
            artifact_seconds=2.0,
            representative_seconds=3.0,
            traced_memory_bytes=256 * 1024 * 1024,
            rss_bytes=512 * 1024 * 1024,
            database_bytes=32 * 1024 * 1024,
            artifact_bytes=4 * 1024 * 1024,
            recompute_fraction=3 / 500,
        ),
    ),
    "epic-150k": BenchmarkProfile(
        "epic-150k",
        "Long 150k-word novel",
        150_000,
        1_500,
        False,
        _profile_budgets(
            total_seconds=60.0,
            generation_seconds=3.0,
            import_seconds=15.0,
            query_seconds=8.0,
            planning_seconds=8.0,
            artifact_seconds=3.0,
            representative_seconds=3.0,
            traced_memory_bytes=512 * 1024 * 1024,
            rss_bytes=1024 * 1024 * 1024,
            database_bytes=96 * 1024 * 1024,
            artifact_bytes=12 * 1024 * 1024,
            recompute_fraction=3 / 1_500,
        ),
    ),
    "serial-500k": BenchmarkProfile(
        "serial-500k",
        "Serial-scale 500k-word project",
        SERIAL_SCALE_WORD_COUNT,
        5_000,
        True,
        _profile_budgets(
            total_seconds=240.0,
            generation_seconds=5.0,
            import_seconds=75.0,
            query_seconds=25.0,
            planning_seconds=25.0,
            artifact_seconds=5.0,
            representative_seconds=5.0,
            traced_memory_bytes=1024 * 1024 * 1024,
            rss_bytes=2 * 1024 * 1024 * 1024,
            database_bytes=320 * 1024 * 1024,
            artifact_bytes=32 * 1024 * 1024,
            recompute_fraction=3 / 5_000,
        ),
    ),
}


def profile_manifest() -> dict[str, Any]:
    material = {
        "schemaVersion": "hapa.novel-scale-benchmark-profiles.v1",
        "suiteVersion": BENCHMARK_SUITE_VERSION,
        "dataClassification": DATA_CLASSIFICATION,
        "generatorVersion": GENERATOR_VERSION,
        "profiles": [OFFICIAL_PROFILES[key].document() for key in OFFICIAL_PROFILES],
        "limitations": list(LIMITATIONS),
    }
    return {**material, "manifestDigest": _canonical_digest(material)}


def _sentence_tokens(scene_index: int, token_count: int, changed: bool) -> list[str]:
    tokens: list[str] = []
    for token_index in range(token_count):
        prefix = "x" if changed and token_index == token_count // 2 else "s"
        token = f"{prefix}{scene_index:05d}w{token_index:03d}"
        if (token_index + 1) % 20 == 0 or token_index + 1 == token_count:
            token += "."
        tokens.append(token)
    return tokens


def generate_synthetic_manuscript(
    profile: BenchmarkProfile,
    *,
    changed_scene_ordinal: int | None = None,
) -> str:
    """Generate exact-size, deterministic, synthetic-public benchmark prose."""

    if profile.target_word_count <= 0 or profile.scene_count < 3:
        raise ValueError("benchmark profile requires positive words and at least three Scenes")
    if profile.chapter_count <= 0:
        raise ValueError("benchmark profile must contain at least one Chapter")
    heading_words = sum(word_count(f"## Chapter {index}") for index in range(1, profile.chapter_count + 1))
    prose_words = profile.target_word_count - heading_words
    if prose_words < profile.scene_count:
        raise ValueError("benchmark profile has too few words for its Scene count")
    per_scene, remainder = divmod(prose_words, profile.scene_count)
    sections: list[str] = []
    for scene_index in range(profile.scene_count):
        if scene_index % SCENES_PER_CHAPTER == 0:
            chapter = scene_index // SCENES_PER_CHAPTER + 1
            if sections:
                sections.append(f"## Chapter {chapter}")
            else:
                sections.append(f"## Chapter {chapter}")
        else:
            sections.append("***")
        scene_words = per_scene + (1 if scene_index < remainder else 0)
        sections.append(
            " ".join(
                _sentence_tokens(
                    scene_index,
                    scene_words,
                    changed_scene_ordinal == scene_index + 1,
                )
            )
        )
    result = "\n\n".join(sections) + "\n"
    if word_count(result) != profile.target_word_count:
        raise ValueError("synthetic manuscript word count drifted")
    return result


def _physical_memory_bytes() -> int | None:
    try:
        pages = int(os.sysconf("SC_PHYS_PAGES"))
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
        return pages * page_size
    except (AttributeError, OSError, TypeError, ValueError):
        return None


def _process_peak_rss_bytes() -> int:
    raw = int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    return raw if sys.platform == "darwin" else raw * 1024


def _machine_metadata(work_root: Path) -> dict[str, Any]:
    stat = os.statvfs(work_root)
    return {
        "system": platform.system(),
        "systemRelease": platform.release(),
        "architecture": platform.machine(),
        "pythonVersion": platform.python_version(),
        "pythonImplementation": platform.python_implementation(),
        "sqliteVersion": sqlite3.sqlite_version,
        "databaseSchemaVersion": SCHEMA_VERSION,
        "logicalCpuCount": os.cpu_count(),
        "physicalMemoryBytes": _physical_memory_bytes(),
        "pointerBits": 64 if sys.maxsize > 2**32 else 32,
        "filesystemBlockSize": int(stat.f_frsize),
        "timingClock": "time.perf_counter",
        "memoryMethods": ["tracemalloc-phase-allocation-peak", "resource-process-peak-rss"],
        "pathDisclosure": "omitted",
    }


def _database_snapshot(db: Database) -> dict[str, Any]:
    db.connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    db_path = db.path
    wal_path = Path(str(db_path) + "-wal")
    shm_path = Path(str(db_path) + "-shm")
    sizes = {
        "sqliteFileBytes": db_path.stat().st_size if db_path.exists() else 0,
        "walFileBytes": wal_path.stat().st_size if wal_path.exists() else 0,
        "sharedMemoryFileBytes": shm_path.stat().st_size if shm_path.exists() else 0,
    }
    page_size = int(db.connection.execute("PRAGMA page_size").fetchone()[0])
    page_count = int(db.connection.execute("PRAGMA page_count").fetchone()[0])
    freelist_count = int(db.connection.execute("PRAGMA freelist_count").fetchone()[0])
    return {
        **sizes,
        "totalDatabaseBytes": sum(sizes.values()),
        "pageSizeBytes": page_size,
        "pageCount": page_count,
        "freelistPageCount": freelist_count,
        "logicalAllocatedBytes": page_size * page_count,
    }


def _artifact_snapshot(root: Path) -> dict[str, Any]:
    files = [path for path in root.rglob("*") if path.is_file()]
    return {
        "artifactFileCount": len(files),
        "artifactBytes": sum(path.stat().st_size for path in files),
    }


def _phase(function: Callable[[], T]) -> tuple[T, dict[str, Any]]:
    gc.collect()
    traced_before = tracemalloc.get_traced_memory()[0]
    tracemalloc.reset_peak()
    started = time.perf_counter()
    result = function()
    elapsed = time.perf_counter() - started
    traced_after, traced_peak = tracemalloc.get_traced_memory()
    return result, {
        "elapsedSeconds": round(elapsed, 6),
        "tracedAllocationPeakBytes": max(0, int(traced_peak - traced_before)),
        "tracedRetainedDeltaBytes": int(traced_after - traced_before),
        "processPeakRssBytesAfter": _process_peak_rss_bytes(),
    }


class SyntheticZeroCandidateProvider:
    """Local contract fixture. It performs no model, network, or Avatar work."""

    def __init__(self) -> None:
        self.contract_invocation_count = 0
        self._next_invocation = 0

    def distillation_provenance(self, **_: Any) -> dict[str, Any]:
        self._next_invocation += 1
        return {
            "invocationId": f"benchmark-contract-{self._next_invocation:06d}",
            "providerId": "synthetic-zero-candidate-provider",
            "providerVersion": "1.0.0",
            "adapterId": "synthetic-benchmark-adapter",
            "adapterVersion": "1.0.0",
            "modelId": "no-model",
            "modelVersion": "0.0.0",
            "promptTemplate": {
                "id": "synthetic-zero-candidate-prompt",
                "version": "1.0.0",
                "digest": digest_text("hapa synthetic zero-candidate benchmark prompt v1"),
            },
            "requestedAt": "2026-01-01T00:00:00Z",
        }

    def invoke_distillation(self, request: Mapping[str, Any], **_: Any) -> dict[str, Any]:
        self.contract_invocation_count += 1
        return {
            "providerResult": {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": [],
            },
            "executionMode": "synthetic-zero-candidate-contract-fixture",
        }


def _representative_source(changed: bool = False) -> str:
    scenes = [
        "r0000 alpha beta gamma delta epsilon.",
        "r0001 alpha beta gamma delta epsilon.",
        "r0002 alpha beta gamma delta epsilon.",
        "r0003 alpha beta gamma delta epsilon.",
        "r0004 alpha beta gamma delta epsilon.",
    ]
    if changed:
        scenes[2] = "r0002 alpha beta gamma delta zeta."
    return "\n\n***\n\n".join(scenes)


def _representative_replay_recovery(db: Database, studio: StoryStudio) -> dict[str, Any]:
    provider = SyntheticZeroCandidateProvider()
    project = studio.create_project("Synthetic benchmark contract fixture")
    base = studio.ingest_text(project["id"], _representative_source(), "benchmark-contract.md")
    service = SemanticDistillationService(db, provider)  # type: ignore[arg-type]
    baseline = service.run_incremental(
        project["id"],
        base["manuscriptVersionId"],
        unit_type="scene",
        actor_id="system:novel-benchmark",
    )
    target = studio.ingest_text(
        project["id"],
        _representative_source(changed=True),
        "benchmark-contract.md",
        change_summary="Synthetic one-Scene benchmark edit",
        actor_id="system:novel-benchmark",
    )
    plan = service.incremental_plan(project["id"], unit_type="scene")
    run = service.run_incremental(
        project["id"],
        unit_type="scene",
        actor_id="system:novel-benchmark",
    )
    replay = service.store.replay_incremental_run(run["runId"])
    recovery = service.store.recover_incremental_runs(project["id"])
    first_batch_replay = service.store.replay(run["units"][0]["batchId"])
    current = studio.get_project(project["id"])
    return {
        "fixtureSceneCount": REPRESENTATIVE_SCENE_COUNT,
        "baselineRecomputedUnitCount": baseline["summary"]["recomputedUnitCount"],
        "incrementalReusedUnitCount": run["summary"]["reusedUnitCount"],
        "incrementalRecomputedUnitCount": run["summary"]["recomputedUnitCount"],
        "incrementalProviderContractInvocationCount": run["summary"]["providerInvocationCount"],
        "totalSyntheticContractInvocationCount": provider.contract_invocation_count,
        "realModelInvocationCount": 0,
        "candidateCount": run["summary"]["candidateCount"],
        "quarantinedCandidateCount": run["summary"]["quarantinedCandidateCount"],
        "runDigest": run["runDigest"],
        "replayValid": replay["valid"],
        "replayWritePerformed": replay["writePerformed"],
        "batchReplayCandidateCount": first_batch_replay["candidateCount"],
        "recoveryValid": recovery["valid"],
        "recoveryRunCount": recovery["runCount"],
        "recoveryWritePerformed": recovery["writePerformed"],
        "acceptedHeadMutationCount": 0,
        "acceptedHeadUnchanged": current["current_manuscript_version_id"] == target["manuscriptVersionId"],
        "canonLayer": run["authority"]["canonLayer"],
        "avatarParticipation": run["authority"]["avatarParticipation"],
    }


def _synthetic_prior_results(units: list[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        str(unit["unitId"]): {
            "batchId": f"synthetic-prior-{index:06d}",
            "payloadDigest": digest_text(f"synthetic-payload-{index}"),
            "replayDigest": digest_text(f"synthetic-replay-{index}"),
            "providerResultDigest": digest_text(f"synthetic-provider-result-{index}"),
            "candidateCount": 0,
            "quarantinedCandidateCount": 0,
            "priorBatchReplayVerified": True,
        }
        for index, unit in enumerate(units)
    }


def _storage_counts(db: Database) -> dict[str, int]:
    counts = db.counts()
    selected = (
        "projects",
        "source_documents",
        "manuscript_versions",
        "chunks",
        "hierarchy_manifests",
        "semantic_distillation_batches",
        "semantic_distillation_candidates",
        "semantic_distillation_incremental_runs",
        "content_artifact_blobs",
        "content_artifact_references",
        "events",
    )
    return {key: counts.get(key, 0) for key in selected}


def _budget_evaluation(
    profile: BenchmarkProfile,
    phases: Mapping[str, Mapping[str, Any]],
    measurements: Mapping[str, Any],
) -> dict[str, Any]:
    budgets = profile.budgets
    gates: list[dict[str, Any]] = []

    def gate(name: str, actual: float | int, budget: float | int, comparison: str) -> None:
        passed = actual <= budget if comparison == "maximum" else actual >= budget
        gates.append({
            "name": name,
            "actual": actual,
            "budget": budget,
            "comparison": comparison,
            "passed": passed,
        })

    for phase_name, maximum in budgets["maxPhaseSeconds"].items():
        gate(f"phase.{phase_name}.elapsedSeconds", phases[phase_name]["elapsedSeconds"], maximum, "maximum")
    total_seconds = round(sum(float(item["elapsedSeconds"]) for item in phases.values()), 6)
    gate("totalElapsedSeconds", total_seconds, budgets["maxTotalSeconds"], "maximum")
    gate(
        "peakTracedAllocationBytes",
        measurements["memory"]["peakTracedAllocationBytes"],
        budgets["maxPeakTracedAllocationBytes"],
        "maximum",
    )
    gate(
        "processPeakRssBytes",
        measurements["memory"]["processPeakRssBytes"],
        budgets["maxProcessPeakRssBytes"],
        "maximum",
    )
    gate(
        "databaseBytes",
        measurements["storage"]["finalDatabase"]["totalDatabaseBytes"],
        budgets["maxDatabaseBytes"],
        "maximum",
    )
    gate(
        "artifactBytes",
        measurements["storage"]["finalArtifacts"]["artifactBytes"],
        budgets["maxArtifactBytes"],
        "maximum",
    )
    gate(
        "databaseBytesPerSourceByte",
        measurements["storage"]["databaseBytesPerSourceByte"],
        budgets["maxDatabaseBytesPerSourceByte"],
        "maximum",
    )
    gate(
        "artifactBytesPerSourceByte",
        measurements["storage"]["artifactBytesPerSourceByte"],
        budgets["maxArtifactBytesPerSourceByte"],
        "maximum",
    )
    incremental = measurements["incrementalPlanning"]
    gate(
        "incrementalRecomputedUnitCount",
        incremental["recomputedUnitCount"],
        budgets["maxIncrementalRecomputedUnits"],
        "maximum",
    )
    gate(
        "incrementalWorkFraction",
        incremental["unitWorkFraction"],
        budgets["maxIncrementalWorkFraction"],
        "maximum",
    )
    gate(
        "incrementalReuseFraction",
        incremental["unitReuseFraction"],
        budgets["minIncrementalReuseFraction"],
        "minimum",
    )
    representative = measurements["representativeReplayRecovery"]
    gate(
        "realModelInvocationCount",
        representative["realModelInvocationCount"],
        budgets["requiredRealModelInvocationCount"],
        "maximum",
    )
    gate(
        "acceptedHeadMutationCount",
        representative["acceptedHeadMutationCount"],
        budgets["requiredAcceptedHeadMutationCount"],
        "maximum",
    )
    return {
        "passed": all(item["passed"] for item in gates),
        "gateCount": len(gates),
        "failedGateCount": sum(not item["passed"] for item in gates),
        "totalElapsedSeconds": total_seconds,
        "gates": gates,
    }


def assert_body_free(value: Any, *, path: str = "report") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            normalized = str(key).replace("_", "").replace("-", "").lower()
            if normalized in FORBIDDEN_BODY_KEYS:
                raise ValueError(f"{path}.{key} is a forbidden body-bearing field")
            assert_body_free(item, path=f"{path}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            assert_body_free(item, path=f"{path}[{index}]")


def _run_profile_at(profile: BenchmarkProfile, work_root: Path) -> dict[str, Any]:
    work_root.mkdir(parents=True, exist_ok=True)
    if any(work_root.iterdir()):
        raise ValueError("benchmark work root must be empty")
    machine = _machine_metadata(work_root)
    phases: dict[str, dict[str, Any]] = {}
    db = None
    tracemalloc.start()
    try:
        base_source, phases["sourceGeneration"] = _phase(
            lambda: generate_synthetic_manuscript(profile)
        )
        base_digest = digest_text(base_source)
        base_bytes = len(base_source.encode("utf-8"))

        def setup() -> tuple[Database, StoryStudio, ContentArtifactStore, dict[str, Any]]:
            db = Database(work_root / "benchmark.sqlite3")
            studio = StoryStudio(db)
            artifact_store = ContentArtifactStore(db, work_root / "artifacts")
            project = studio.create_project(
                f"Synthetic {profile.profile_id} benchmark",
                actor_id="system:novel-benchmark",
            )
            return db, studio, artifact_store, project

        (db, studio, artifact_store, project), phases["databaseSetup"] = _phase(setup)
        initial_database = _database_snapshot(db)
        initial_artifacts = _artifact_snapshot(artifact_store.root)

        base, phases["baseImport"] = _phase(
            lambda: studio.ingest_text(
                project["id"],
                base_source,
                f"synthetic-{profile.profile_id}.md",
                actor_id="system:novel-benchmark",
                change_summary="Synthetic benchmark base import",
            )
        )
        after_base_import = _database_snapshot(db)

        base_artifact, phases["baseArtifactSnapshot"] = _phase(
            lambda: artifact_store.put_text(
                project["id"],
                base_source,
                artifact_kind="manuscript-snapshot",
                media_type="text/markdown",
                owner_type="manuscript-version",
                owner_id=base["manuscriptVersionId"],
                relation="benchmark-snapshot",
                attributes={
                    "sourceName": f"synthetic-{profile.profile_id}.md",
                    "wordCount": profile.target_word_count,
                    "changeSummary": "Synthetic benchmark base snapshot",
                },
                actor_id="system:novel-benchmark",
            )
        )
        after_base_artifact = _artifact_snapshot(artifact_store.root)

        hierarchy_store = HierarchyStore(db)

        def query_hierarchy() -> tuple[dict[str, Any], dict[str, Any]]:
            hierarchy = hierarchy_store.inspect(project["id"], base["manuscriptVersionId"])
            counts = Counter(item["type"] for item in hierarchy["units"])
            scenes = [item for item in hierarchy["units"] if item["type"] == "scene"]
            middle = scenes[len(scenes) // 2]
            return hierarchy, {
                "manifestId": hierarchy["manifestId"],
                "projectionDigest": hierarchy["projectionDigest"],
                "unitCount": len(hierarchy["units"]),
                "unitCountsByType": {key: counts.get(key, 0) for key in ("book", "part", "chapter", "scene", "beat", "span")},
                "middleSceneUnitId": middle["unitId"],
                "middleSceneDigest": middle["contentDigest"],
                "middleSceneWordCount": middle["wordCount"],
            }

        (base_hierarchy, hierarchy_result), phases["hierarchyQuery"] = _phase(query_hierarchy)
        planning_provider = SyntheticZeroCandidateProvider()
        service = SemanticDistillationService(db, planning_provider)  # type: ignore[arg-type]
        full_plan, phases["fullSemanticPlanning"] = _phase(
            lambda: service.plan(
                project["id"],
                base["manuscriptVersionId"],
                unit_type="scene",
            )
        )
        full_planning_result = {
            "requestedUnitType": full_plan["requestedUnitType"],
            "eligibleUnitCount": full_plan["eligibleUnitCount"],
            "maximumSourceCharactersPerInvocation": full_plan["maximumSourceCharactersPerInvocation"],
            "planDigest": _canonical_digest(full_plan),
            "providerInvocationPerformed": False,
            "realModelInvocationCount": 0,
        }

        target_source, phases["editGeneration"] = _phase(
            lambda: generate_synthetic_manuscript(
                profile,
                changed_scene_ordinal=profile.changed_scene_ordinal,
            )
        )
        target_digest = digest_text(target_source)
        target_bytes = len(target_source.encode("utf-8"))
        target, phases["editImport"] = _phase(
            lambda: studio.ingest_text(
                project["id"],
                target_source,
                f"synthetic-{profile.profile_id}.md",
                actor_id="system:novel-benchmark",
                change_summary="Synthetic one-token middle-Scene edit",
            )
        )
        after_target_import = _database_snapshot(db)

        target_artifact, phases["targetArtifactSnapshot"] = _phase(
            lambda: artifact_store.put_text(
                project["id"],
                target_source,
                artifact_kind="manuscript-snapshot",
                media_type="text/markdown",
                owner_type="manuscript-version",
                owner_id=target["manuscriptVersionId"],
                relation="benchmark-snapshot",
                attributes={
                    "sourceName": f"synthetic-{profile.profile_id}.md",
                    "wordCount": profile.target_word_count,
                    "changeSummary": "Synthetic one-token middle-Scene edit snapshot",
                },
                actor_id="system:novel-benchmark",
            )
        )
        target_reference_id = target_artifact["reference"]["referenceId"]
        artifact_replay = artifact_store.replay_reference(project["id"], target_reference_id)

        def incremental_plan() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            target_hierarchy = hierarchy_store.inspect(project["id"], target["manuscriptVersionId"])
            base_scenes = [item for item in base_hierarchy["units"] if item["type"] == "scene"]
            target_scenes = [item for item in target_hierarchy["units"] if item["type"] == "scene"]
            planned = plan_unit_changes(
                base_scenes,
                target_scenes,
                _synthetic_prior_results(base_scenes),
                base_all_units=base_hierarchy["units"],
                target_all_units=target_hierarchy["units"],
            )
            reused = sum(item["action"] == "reuse" for item in planned)
            recomputed = len(planned) - reused
            recomputed_chars = sum(
                item["targetUnit"]["endOffset"] - item["targetUnit"]["startOffset"]
                for item in planned
                if item["action"] == "recompute"
            )
            total_chars = sum(
                item["targetUnit"]["endOffset"] - item["targetUnit"]["startOffset"]
                for item in planned
            )
            return planned, {
                "plannerVersion": "hapa-incremental-semantic-distiller/1.0.0",
                "priorResultBoundary": "deterministic-synthetic-replay-eligible-manifest",
                "priorResultReplayPerformedAtScale": False,
                "actualSealedReplayCoverage": "five-Scene-representative-fixture",
                "eligibleUnitCount": len(planned),
                "reusedUnitCount": reused,
                "recomputedUnitCount": recomputed,
                "providerInvocationUpperBound": recomputed,
                "unitReuseFraction": round(reused / len(planned), 9) if planned else 0.0,
                "unitWorkFraction": round(recomputed / len(planned), 9) if planned else 0.0,
                "characterWorkFraction": round(recomputed_chars / total_chars, 9) if total_chars else 0.0,
                "affectedUnitOrdinals": [
                    index + 1 for index, item in enumerate(planned) if item["action"] == "recompute"
                ],
                "changedSceneOrdinal": profile.changed_scene_ordinal,
                "dependencyRadius": 1,
                "realModelInvocationCount": 0,
                "acceptedHeadMutationCount": 0,
                "planDigest": _canonical_digest(planned),
            }

        (_, incremental_result), phases["incrementalPlanning"] = _phase(incremental_plan)
        representative_result, phases["representativeReplayRecovery"] = _phase(
            lambda: _representative_replay_recovery(db, studio)
        )

        final_database = _database_snapshot(db)
        final_artifacts = _artifact_snapshot(artifact_store.root)
        counts = _storage_counts(db)
        artifact_integrity = {
            "baseDigest": base_artifact["reference"]["artifact"]["digest"],
            "targetDigest": target_artifact["reference"]["artifact"]["digest"],
            "targetReplayValid": artifact_replay["valid"],
            "targetReplayWritePerformed": artifact_replay["writePerformed"],
            "uniqueBlobCount": counts["content_artifact_blobs"],
            "referenceCount": counts["content_artifact_references"],
        }

        peak_traced = max(item["tracedAllocationPeakBytes"] for item in phases.values())
        process_peak_rss = max(item["processPeakRssBytesAfter"] for item in phases.values())
        measurements: dict[str, Any] = {
            "phases": phases,
            "hierarchyQuery": hierarchy_result,
            "fullSemanticPlanning": full_planning_result,
            "incrementalPlanning": incremental_result,
            "representativeReplayRecovery": representative_result,
            "artifactIntegrity": artifact_integrity,
            "memory": {
                "peakTracedAllocationBytes": peak_traced,
                "peakTracedAllocationMiB": _mib(peak_traced),
                "processPeakRssBytes": process_peak_rss,
                "processPeakRssMiB": _mib(process_peak_rss),
            },
            "storage": {
                "initialDatabase": initial_database,
                "afterBaseImportDatabase": after_base_import,
                "afterTargetImportDatabase": after_target_import,
                "finalDatabase": final_database,
                "initialArtifacts": initial_artifacts,
                "afterBaseArtifact": after_base_artifact,
                "finalArtifacts": final_artifacts,
                "databaseGrowthBytes": final_database["totalDatabaseBytes"] - initial_database["totalDatabaseBytes"],
                "artifactGrowthBytes": final_artifacts["artifactBytes"] - initial_artifacts["artifactBytes"],
                "databaseBytesPerSourceByte": round(final_database["totalDatabaseBytes"] / base_bytes, 6),
                "artifactBytesPerSourceByte": round(final_artifacts["artifactBytes"] / base_bytes, 6),
                "counts": counts,
            },
        }
        budget_evaluation = _budget_evaluation(profile, phases, measurements)
        material = {
            "schemaVersion": PROFILE_REPORT_VERSION,
            "suiteVersion": BENCHMARK_SUITE_VERSION,
            "generatedAt": utc_now(),
            "profile": profile.document(),
            "machine": machine,
            "data": {
                "classification": DATA_CLASSIFICATION,
                "generatorVersion": GENERATOR_VERSION,
                "generatorSeed": "deterministic-indexed-token-v1",
                "inputKind": "repository-generated-synthetic",
                "realUserMaterialUsed": False,
                "externalCorpusUsed": False,
                "sourceBodiesIncludedInReport": False,
                "baseWordCount": word_count(base_source),
                "targetWordCount": word_count(target_source),
                "baseByteCount": base_bytes,
                "targetByteCount": target_bytes,
                "baseDigest": base_digest,
                "targetDigest": target_digest,
                "wordCountPreserved": word_count(base_source) == word_count(target_source),
                "byteCountPreserved": base_bytes == target_bytes,
                "changedSceneOrdinal": profile.changed_scene_ordinal,
                "changedTokenCount": 1,
            },
            "workload": {
                "profileManifestDigest": profile_manifest()["manifestDigest"],
                "workloadDigest": _canonical_digest({
                    "profile": profile.document(),
                    "generatorVersion": GENERATOR_VERSION,
                    "phaseNames": list(PHASE_NAMES),
                    "representativeSceneCount": REPRESENTATIVE_SCENE_COUNT,
                }),
                "phaseNames": list(PHASE_NAMES),
                "processIsolation": "fresh-child-process-and-temporary-storage-root",
                "databaseRetention": "deleted-after-measurement",
                "realModelInvocationAllowed": False,
            },
            "measurements": measurements,
            "budgetEvaluation": budget_evaluation,
            "limitations": list(LIMITATIONS),
            "ownership": {
                "originWriter": "hapa-wisdom-studio",
                "telemetrySubscribers": ["hapa-telemetry-node", "Overwatch Node"],
                "externalWritebackPerformed": False,
            },
            "authority": {
                "providerInvocationPerformed": False,
                "realModelInvocationCount": 0,
                "avatarParticipation": "not-invoked",
                "canonMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "externalMutationPerformed": False,
                "bodyFreeReport": True,
            },
        }
        report = {**material, "reportDigest": _canonical_digest(material)}
        assert_body_free(report)
        validate_profile_report(report)
        return report
    finally:
        if db is not None:
            db.close()
        tracemalloc.stop()


def run_profile(
    profile: BenchmarkProfile | str,
    work_root: str | Path | None = None,
) -> dict[str, Any]:
    resolved = OFFICIAL_PROFILES[profile] if isinstance(profile, str) else profile
    if work_root is not None:
        return _run_profile_at(resolved, Path(work_root))
    with tempfile.TemporaryDirectory(prefix=f"hapa-{resolved.profile_id}-") as directory:
        return _run_profile_at(resolved, Path(directory))


def validate_profile_report(value: Mapping[str, Any]) -> dict[str, Any]:
    report = copy.deepcopy(dict(value))
    supplied = report.pop("reportDigest", None)
    if report.get("schemaVersion") != PROFILE_REPORT_VERSION:
        raise ValueError("benchmark profile schemaVersion is unsupported")
    if supplied != _canonical_digest(report):
        raise ValueError("benchmark profile report digest mismatch")
    if report.get("authority", {}).get("bodyFreeReport") is not True:
        raise ValueError("benchmark profile must declare a body-free report")
    if report.get("authority", {}).get("realModelInvocationCount") != 0:
        raise ValueError("benchmark profile must not invoke a real model")
    assert_body_free(value)
    return {**report, "reportDigest": supplied}


def build_suite_report(profile_reports: list[Mapping[str, Any]]) -> dict[str, Any]:
    validated = [validate_profile_report(item) for item in profile_reports]
    profile_ids = [item["profile"]["profileId"] for item in validated]
    if len(profile_ids) != len(set(profile_ids)):
        raise ValueError("benchmark suite repeats a profile")
    material = {
        "schemaVersion": BENCHMARK_SCHEMA_VERSION,
        "suiteVersion": BENCHMARK_SUITE_VERSION,
        "generatedAt": utc_now(),
        "profileManifest": profile_manifest(),
        "profiles": validated,
        "summary": {
            "profileCount": len(validated),
            "passedProfileCount": sum(item["budgetEvaluation"]["passed"] for item in validated),
            "failedProfileCount": sum(not item["budgetEvaluation"]["passed"] for item in validated),
            "passed": all(item["budgetEvaluation"]["passed"] for item in validated),
            "totalTargetWordCount": sum(item["profile"]["targetWordCount"] for item in validated),
            "totalRealModelInvocationCount": 0,
            "totalAcceptedHeadMutationCount": 0,
            "sourceBodiesIncluded": False,
        },
        "reproduction": {
            "command": "python3 scripts/run_novel_benchmark.py --all --output-dir benchmarks/novel-scale/latest --enforce-budgets",
            "profileIsolation": "one fresh Python child and temporary DB/artifact root per profile",
            "timingRepetitionsPerProfile": 1,
            "syntheticOnly": True,
            "networkRequired": False,
            "realModelRequired": False,
        },
        "limitations": list(LIMITATIONS),
        "ownership": {
            "originWriter": "hapa-wisdom-studio",
            "telemetrySubscribers": ["hapa-telemetry-node", "Overwatch Node"],
            "evidenceWriteTarget": "repository benchmark JSON and Markdown only",
            "externalWritebackPerformed": False,
        },
        "authority": {
            "bodyFreeReport": True,
            "providerInvocationPerformed": False,
            "realModelInvocationCount": 0,
            "avatarParticipation": "not-invoked",
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "externalMutationPerformed": False,
        },
    }
    suite = {**material, "suiteDigest": _canonical_digest(material)}
    assert_body_free(suite)
    validate_suite_report(suite)
    return suite


def validate_suite_report(value: Mapping[str, Any]) -> dict[str, Any]:
    report = copy.deepcopy(dict(value))
    supplied = report.pop("suiteDigest", None)
    if report.get("schemaVersion") != BENCHMARK_SCHEMA_VERSION:
        raise ValueError("benchmark suite schemaVersion is unsupported")
    if supplied != _canonical_digest(report):
        raise ValueError("benchmark suite digest mismatch")
    for profile in report.get("profiles", []):
        validate_profile_report(profile)
    if report.get("summary", {}).get("sourceBodiesIncluded") is not False:
        raise ValueError("benchmark suite must remain body-free")
    assert_body_free(value)
    return {**report, "suiteDigest": supplied}


def render_markdown(suite_value: Mapping[str, Any]) -> str:
    suite = validate_suite_report(suite_value)
    lines = [
        "# Hapa Wisdom Studio Novel-Scale Benchmark",
        "",
        f"Suite `{suite['suiteVersion']}` · digest `{suite['suiteDigest']}`",
        "",
        "This report is body-free and uses deterministic repository-generated synthetic material only. No real provider, model, Avatar, network service, canon mutation, or accepted-head mutation participated.",
        "",
        "## Results",
        "",
        "| Profile | Words | Scenes | Import base | Full plan | Edit import | Incremental plan | Reused / recomputed | Peak RSS | DB | Artifacts | Budget |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for report in suite["profiles"]:
        phases = report["measurements"]["phases"]
        incremental = report["measurements"]["incrementalPlanning"]
        memory = report["measurements"]["memory"]
        storage = report["measurements"]["storage"]
        lines.append(
            "| {label} | {words:,} | {scenes:,} | {base:.3f}s | {full:.3f}s | {edit:.3f}s | {incremental_seconds:.3f}s | {reused:,} / {recomputed:,} | {rss:.1f} MiB | {db:.1f} MiB | {artifacts:.1f} MiB | {budget} |".format(
                label=report["profile"]["label"],
                words=report["profile"]["targetWordCount"],
                scenes=report["profile"]["sceneCount"],
                base=phases["baseImport"]["elapsedSeconds"],
                full=phases["fullSemanticPlanning"]["elapsedSeconds"],
                edit=phases["editImport"]["elapsedSeconds"],
                incremental_seconds=phases["incrementalPlanning"]["elapsedSeconds"],
                reused=incremental["reusedUnitCount"],
                recomputed=incremental["recomputedUnitCount"],
                rss=memory["processPeakRssMiB"],
                db=_mib(storage["finalDatabase"]["totalDatabaseBytes"]),
                artifacts=_mib(storage["finalArtifacts"]["artifactBytes"]),
                budget="PASS" if report["budgetEvaluation"]["passed"] else "FAIL",
            )
        )
    lines.extend([
        "",
        "## Profile evidence",
        "",
    ])
    for report in suite["profiles"]:
        incremental = report["measurements"]["incrementalPlanning"]
        representative = report["measurements"]["representativeReplayRecovery"]
        budget = report["budgetEvaluation"]
        machine = report["machine"]
        lines.extend([
            f"### {report['profile']['label']}",
            "",
            f"- Machine: {machine['system']} {machine['systemRelease']} / {machine['architecture']}; Python {machine['pythonVersion']}; SQLite {machine['sqliteVersion']}; {machine['logicalCpuCount']} logical CPUs; physical memory metadata `{machine['physicalMemoryBytes']}` bytes.",
            f"- One middle-Scene edit affected unit ordinals `{incremental['affectedUnitOrdinals']}`; {incremental['recomputedUnitCount']} of {incremental['eligibleUnitCount']} units recomputed ({incremental['unitWorkFraction']:.6%}).",
            f"- Full-scale prior-result boundary: `{incremental['priorResultBoundary']}`; replay at scale `{incremental['priorResultReplayPerformedAtScale']}`.",
            f"- Representative sealed fixture: replay valid `{representative['replayValid']}`, recovery valid `{representative['recoveryValid']}`, writes during replay/recovery `{representative['replayWritePerformed'] or representative['recoveryWritePerformed']}`, real model calls `{representative['realModelInvocationCount']}`.",
            f"- Budget: {'PASS' if budget['passed'] else 'FAIL'}; {budget['failedGateCount']} failed of {budget['gateCount']} gates; measured phase total {budget['totalElapsedSeconds']:.3f}s.",
            f"- Profile report digest: `{report['reportDigest']}`.",
            "",
        ])
    lines.extend([
        "## Reproduction",
        "",
        "```bash",
        suite["reproduction"]["command"],
        "```",
        "",
        "Each profile runs in a fresh Python child with a temporary SQLite database and content-artifact root. Timing values are machine observations, not deterministic constants; source/workload digests make the workload identity reproducible.",
        "",
        "## Limitations",
        "",
    ])
    lines.extend(f"- {item}" for item in suite["limitations"])
    lines.extend([
        "",
        "## Ownership",
        "",
        "Hapa Wisdom Studio owns and writes this benchmark evidence. Hapa Telemetry Node and Overwatch Node are named subscribers only; this run performed no external writeback.",
        "",
    ])
    return "\n".join(lines)


def write_suite_report(
    suite_value: Mapping[str, Any],
    output_directory: str | Path,
) -> dict[str, str]:
    suite = validate_suite_report(suite_value)
    root = Path(output_directory)
    root.mkdir(parents=True, exist_ok=True)
    json_path = root / "novel-scale-benchmark.json"
    markdown_path = root / "novel-scale-benchmark.md"
    json_path.write_text(json_dump(suite) + "\n", encoding="utf-8")
    markdown_path.write_text(render_markdown(suite), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(markdown_path)}
