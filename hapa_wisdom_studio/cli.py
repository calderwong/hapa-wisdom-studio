from __future__ import annotations

import argparse
import hashlib
import json
import mimetypes
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from . import __version__
from .activation_bundles import ActivationBundleRegistry, ActivationBundleSourceAuditError
from .agent_registry import AgentRegistryClient
from .agent_telemetry import AgentTelemetryError, project_agent_telemetry
from .analysis import WisdomEngine
from .ai_job_cli import add_ai_job_parser, execute_ai_job_command
from .ai_jobs import AIJobError
from .mode_cli import add_mode_parser, execute_mode_command
from .heuristic_semantic_migration import HeuristicSemanticMigrationError
from .heuristic_semantic_migration_cli import (
    add_heuristic_semantic_migration_parser,
    execute_heuristic_semantic_migration_command,
)
from .mode_orchestrator import ModeOrchestrationError
from .opportunity_workflow import OpportunityWorkflowError, OpportunityWorkflowStore, STATES as OPPORTUNITY_STATES
from .tool_authority import ToolAuthorityError
from .tool_authority_cli import (
    add_tool_authority_parser,
    execute_tool_authority_command,
)
from .rewrite_variant_cli import (
    add_rewrite_variant_parser,
    execute_rewrite_variant_command,
)
from .rewrite_variant_store import RewriteVariantError, RewriteVariantStore
from .rewrite_review import RewriteReviewError, RewriteReviewService
from .avatar_executor import AvatarExecutorError, HermesAvatarExecutor
from .avatar_councils import AvatarCouncilError
from .avatar_council_cli import (
    add_avatar_council_parser,
    execute_avatar_council_command,
)
from .artifact_store import (
    ArtifactStoreError,
    ArtifactStoreOwnershipError,
    ContentArtifactStore,
    OWNER_TYPES,
)
from .branch_diff import BranchDiffError, BranchDiffStore
from .blind_evaluation import BlindEvaluationError, BlindEvaluationStore
from .blind_evaluation_surfaces import (
    create_blind_session_from_request,
    create_reader_profile_from_request,
    list_blind_sessions,
    list_reader_profiles,
    revise_reader_profile_from_request,
    scoped_blind_packet,
    scoped_blind_replay,
    scoped_blind_session,
    scoped_reader_profile,
    seal_blind_session_from_request,
    submit_blind_result_from_request,
)
from .card_answer_service import CardAnswerService
from .card_answers import CardAnswerError
from .card_quality import (
    default_card_reasoning_quality_suite,
    evaluate_card_reasoning_quality,
)
from .cards import CardCatalog, verify_catalog_source
from .causality_graph import CausalityGraphError, CausalityGraphStore
from .continuity_sentinel import ContinuitySentinelError, ContinuitySentinelStore
from .causality_surfaces import (
    append_causality_graph_from_request,
    scoped_causality_graph,
    scoped_causality_replay,
)
from .db import SCHEMA_VERSION, Database, default_db_path, utc_now
from .distillation_service import SemanticDistillationService
from .distillation_store import REVIEW_DECISIONS
from .experience_store import ExperienceIntegrityError, ExperienceStore
from .experience_surfaces import (
    EXPERIENCE_HUMAN_ACTOR,
    assert_experience_scope,
    scoped_experience_event,
    validate_human_experience_request,
)
from .memory import MemoryIntegrityError, MemoryStore, inventory_codex_rollouts
from .memory_operations import MemoryOperations
from .m6_status import m6_status_document
from .memory_bridge import MemoryBridgeError, MemoryBridgeStore, ownership_map
from .media_handoffs import MediaHandoffError
from .media_handoff_cli import (
    add_media_handoff_parser,
    execute_media_handoff_command,
)
from .novel_benchmark import OFFICIAL_PROFILES, build_suite_report, run_profile
from .evidence_anchor_rebase import EvidenceAnchorError, EvidenceAnchorRebaseStore
from .evidence_anchor_surfaces import (
    assert_evidence_project,
    create_anchor_from_request,
    propose_rebase_from_request,
    quote_redacted_public_document,
    review_rebase_from_request,
    scoped_anchor,
    scoped_rebase,
    scoped_review,
)
from .provider_contract import provider_contract_document
from .provider_qualification import qualify_local_provider
from .providers import ProviderRegistry
from .patch_preview import PatchPreviewError, PatchPreviewStore
from .partial_merge import PartialMergeError, PartialMergeStore
from .partial_merge_acceptance import (
    PartialMergeAcceptanceError,
    PartialMergeAcceptanceStore,
)
from .writer_generation import WriterGenerationError, WriterGenerationStore
from .wisdom_candidates import WisdomCandidateError, WisdomCandidateStore
from .wisdom_specialists import WisdomSpecialistWorkbench
from .revision_pass_service import RevisionPassService
from .revision_pass_store import RevisionPassStoreError
from .revision_passes import CANONICAL_PASSES, RevisionPassPolicyError
from .reverse_outline import (
    ReverseOutlineError,
    ReverseOutlineStore,
    plan_action_from_request,
)
from .source_registry import SourceRegistry, SourceRegistryError
from .semantic_quality import SemanticQualityError, evaluate_semantic_quality
from .semantic_quality_reference import (
    replay_semantic_quality_reference,
    semantic_quality_reference_report,
)
from .semantic_review_workbench import (
    CANDIDATE_CLASSES,
    SOURCE_KINDS,
    SemanticReviewError,
    SemanticReviewWorkbench,
)
from .subdeck_taxonomy import SubdeckTaxonomy, SubdeckTaxonomyError
from .tag_registry import TagRegistry, TagRegistryError
from .server import (
    CAPABILITIES,
    REVISION_HUMAN_ACTOR,
    assert_revision_record_project,
    capabilities_document,
    content_artifact_read_document,
    decide_revision_head,
    default_token_path,
    ensure_token,
    readiness_document,
    runtime_settings_document,
    revision_head_document,
    revision_head_history,
    serve,
)
from .story import StoryStudio
from .storyboard import ARTIFACT_TYPES, DECISION_STATES
from .storyboard_service import StoryboardGenerationService
from .storyboard_workbench import StoryboardWorkbenchError
from .storyboard_workbench_cli import (
    add_storyboard_workbench_parser,
    execute_storyboard_workbench_command,
)
from .project_bundle import ProjectBundle, ProjectBundleError
from .workspace_backup import WorkspaceBackup, WorkspaceBackupError


DEFAULT_CATALOG = Path.home() / "Desktop" / "boba-tea-strum-set" / "hapa_card_catalog.csv"


def emit(payload: Any) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))


def load_json_arg(value: str | None, default: Any = None) -> Any:
    if not value:
        return default
    stripped = value.lstrip()
    if stripped.startswith(("{", "[")):
        return json.loads(value)
    source = Path(value).expanduser()
    try:
        if source.is_file():
            return json.loads(source.read_text(encoding="utf-8"))
    except OSError:
        pass
    return json.loads(value)


def load_evidence_json_arg(value: str) -> Any:
    try:
        return load_json_arg(value)
    except (OSError, json.JSONDecodeError) as error:
        raise EvidenceAnchorError(
            "evidence_anchor_input_invalid",
            "evidence anchor mutation requires one valid JSON object",
            status=400,
        ) from error


def load_causality_json_arg(value: str) -> Any:
    try:
        return load_json_arg(value)
    except (OSError, json.JSONDecodeError) as error:
        raise CausalityGraphError(
            "causality_graph_input_invalid",
            "causality graph append requires one valid JSON object",
            status=400,
        ) from error


def load_blind_json_arg(value: str) -> dict[str, Any]:
    try:
        payload = load_json_arg(value)
    except (OSError, json.JSONDecodeError) as error:
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            "blind evaluation mutation requires one valid JSON object",
            status=400,
        ) from error
    if not isinstance(payload, dict):
        raise BlindEvaluationError(
            "blind_evaluation_input_invalid",
            "blind evaluation mutation requires one valid JSON object",
            status=400,
        )
    return payload


def merge_request_options(request: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
    """Overlay only options explicitly supplied on the command line."""

    for key, value in options.items():
        if value not in (None, "", []):
            request[key] = value
    return request


def split_cli_values(values: list[str] | None) -> list[str]:
    return [
        item.strip()
        for value in values or []
        for item in value.split(",")
        if item.strip()
    ]


def story_artifact_cli_options(args: argparse.Namespace, include_group: bool = False) -> dict[str, Any]:
    """Translate only explicitly supplied storyboard flags to store options."""

    mapping = {
        "decision_state": "decision_state",
        "source_unit": "source_unit_ids",
        "manuscript_version": "manuscript_version_id",
        "hierarchy_digest": "hierarchy_projection_digest",
        "story_object": "story_object_ids",
        "run_id": "run_ids",
        "parent_artifact": "parent_artifact_id",
        "alternative": "alternative_artifact_ids",
    }
    result = {
        target: getattr(args, source)
        for source, target in mapping.items()
        if hasattr(args, source) and getattr(args, source) is not None
    }
    if hasattr(args, "card_ref") and args.card_ref is not None:
        result["card_refs"] = [load_json_arg(value) for value in args.card_ref]
    if hasattr(args, "provenance") and args.provenance is not None:
        result["provenance"] = load_json_arg(args.provenance)
    if include_group and getattr(args, "alternative_group_key", None) is not None:
        result["alternative_group_key"] = args.alternative_group_key
    return result


def put_content_artifact_from_cli(
    store: ContentArtifactStore,
    args: argparse.Namespace,
    artifact_kind: str,
) -> dict[str, Any]:
    attributes = load_json_arg(args.attributes, {})
    if not isinstance(attributes, dict):
        raise ArtifactStoreError(
            "artifact_store_input_invalid",
            "--attributes must resolve to a JSON object",
        )
    attributes = dict(attributes)
    if artifact_kind == "manuscript-diff":
        for field, value in (
            ("baseArtifactDigest", args.base_digest),
            ("targetArtifactDigest", args.target_digest),
            ("changeSummary", args.change_summary),
        ):
            if value is None:
                continue
            if field in attributes and attributes[field] != value:
                raise ArtifactStoreError(
                    "artifact_store_input_invalid",
                    f"--attributes.{field} conflicts with its explicit CLI option",
                )
            attributes[field] = value
    source_path = Path(args.file).expanduser() if args.file is not None else None
    if source_path is not None:
        if source_path.is_symlink() or not source_path.is_file():
            raise ArtifactStoreError(
                "artifact_store_path_invalid",
                "--file must name a regular non-symlink file",
            )
        attributes.setdefault("sourceName", source_path.name)
    media_type = args.media_type
    if media_type is None:
        if source_path is not None:
            media_type = mimetypes.guess_type(source_path.name)[0]
        if media_type is None:
            media_type = (
                "text/markdown"
                if artifact_kind == "manuscript-snapshot"
                else "text/x-diff"
            )
    options = {
        "artifact_kind": artifact_kind,
        "media_type": media_type,
        "owner_type": args.owner_type,
        "owner_id": args.owner_id or args.project_id,
        "relation": args.relation or (
            "snapshot" if artifact_kind == "manuscript-snapshot" else "diff"
        ),
        "attributes": attributes,
        "actor_id": args.actor_id,
        "reference_id": args.reference_id,
        "expected_digest": args.expected_digest,
    }
    if source_path is None:
        return store.put_text(
            args.project_id,
            args.text,
            encoding="utf-8",
            **options,
        )
    with source_path.open("rb") as source:
        return store.put_stream(
            args.project_id,
            source,
            encoding=args.encoding,
            **options,
        )


def export_content_artifact_file(
    store: ContentArtifactStore,
    project_id: str,
    reference_id: str,
    destination: str,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    reference = store.get_reference(project_id, reference_id)
    if reference is None:
        # The public read preserves the store's project-scoped 404 semantics.
        store.read_bytes(project_id, reference_id)
        raise AssertionError("unreachable")
    content = store.read_bytes(project_id, reference_id)
    target = Path(destination).expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        suffix=".tmp",
        dir=target.parent,
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
        os.chmod(temporary, 0o600)
        if overwrite:
            os.replace(temporary, target)
        else:
            try:
                os.link(temporary, target, follow_symlinks=False)
            except FileExistsError as error:
                raise ArtifactStoreError(
                    "artifact_store_export_exists",
                    "artifact export destination already exists",
                    409,
                ) from error
            temporary.unlink()
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return {
        "schemaVersion": "hapa.content-artifact-file-export.v1",
        "projectId": project_id,
        "referenceId": reference_id,
        "artifactDigest": reference["artifact"]["digest"],
        "byteCount": reference["artifact"]["byteCount"],
        "destination": str(target.resolve()),
        "verified": True,
    }


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hapa-wisdom", description="Hapa Wisdom Studio CLI")
    root.add_argument("--db", default=str(default_db_path()), help="SQLite database path")
    root.add_argument("--version", action="version", version=__version__)
    commands = root.add_subparsers(dest="command", required=True)

    commands.add_parser("health")
    commands.add_parser("status")
    commands.add_parser("readiness")
    commands.add_parser("provider-contract")
    providers = commands.add_parser("providers")
    provider_sub = providers.add_subparsers(dest="provider_command", required=True)
    provider_sub.add_parser("list")
    provider_show = provider_sub.add_parser("show")
    provider_show.add_argument("provider_id")
    provider_probe = provider_sub.add_parser("probe")
    provider_probe.add_argument("provider_id")
    provider_probe.add_argument("--depth", choices=["reachability", "compatibility", "canary"], default="reachability")
    provider_probe.add_argument("--model")
    provider_qualify = provider_sub.add_parser(
        "qualify",
        help="Run exact-revision capability canaries and emit one non-mutating qualification receipt",
    )
    provider_qualify.add_argument("provider_id")
    provider_qualify.add_argument("model_id")
    provider_qualify.add_argument(
        "--rgb-qualification",
        help="Existing trusted memory RGB qualification ID in --db",
    )
    provider_select = provider_sub.add_parser("select")
    provider_select.add_argument("provider_id")
    provider_select.add_argument("model_id")
    provider_invoke = provider_sub.add_parser("invoke")
    provider_invoke.add_argument("provider_id")
    provider_invoke.add_argument("model_id")
    provider_invoke.add_argument("request", help="Provider request JSON string or path")
    commands.add_parser("capabilities")
    agent_telemetry = commands.add_parser(
        "agent-telemetry",
        help="Read project-scoped body-free model and Experience telemetry",
    )
    agent_telemetry.add_argument("project_id")

    workspace_backup = commands.add_parser(
        "workspace-backup",
        help="Create, verify, freshly restore, and drill a complete Studio workspace backup",
    )
    workspace_backup_sub = workspace_backup.add_subparsers(dest="workspace_backup_command", required=True)
    backup_create = workspace_backup_sub.add_parser("create")
    backup_create.add_argument("destination")
    backup_create.add_argument("--artifact-root")
    backup_create.add_argument("--overwrite", action="store_true")
    backup_verify = workspace_backup_sub.add_parser("verify")
    backup_verify.add_argument("archive")
    backup_restore = workspace_backup_sub.add_parser("restore")
    backup_restore.add_argument("archive")
    backup_restore.add_argument("target_database")
    backup_restore.add_argument("--target-artifact-root")
    backup_restore.add_argument("--rebuild-projections", action="store_true")
    backup_rebuild = workspace_backup_sub.add_parser("rebuild-projections")
    backup_rebuild.add_argument("database")
    backup_drill = workspace_backup_sub.add_parser("drill")
    backup_drill.add_argument("work_root")
    backup_drill.add_argument("--artifact-root")

    project_bundle = commands.add_parser(
        "project-bundle",
        help="Create, verify, and freshly restore a project-scoped portable bundle",
    )
    project_bundle_sub = project_bundle.add_subparsers(dest="project_bundle_command", required=True)
    project_bundle_create = project_bundle_sub.add_parser("create")
    project_bundle_create.add_argument("project_id")
    project_bundle_create.add_argument("destination")
    project_bundle_create.add_argument("--scope", choices=["private", "public"], default="private")
    project_bundle_create.add_argument("--artifact-root")
    project_bundle_create.add_argument("--overwrite", action="store_true")
    project_bundle_verify = project_bundle_sub.add_parser("verify")
    project_bundle_verify.add_argument("archive")
    project_bundle_restore = project_bundle_sub.add_parser("restore")
    project_bundle_restore.add_argument("archive")
    project_bundle_restore.add_argument("target_database")
    project_bundle_restore.add_argument("--target-artifact-root")
    project_bundle_drill = project_bundle_sub.add_parser("drill")
    project_bundle_drill.add_argument("project_id")
    project_bundle_drill.add_argument("work_root")
    project_bundle_drill.add_argument("--artifact-root")

    registry = commands.add_parser("agent-registry")
    registry_sub = registry.add_subparsers(dest="agent_registry_command", required=True)
    registry_sub.add_parser("status")
    registry_sub.add_parser("list")
    registry_resolve = registry_sub.add_parser("resolve")
    registry_resolve.add_argument("agent_id")
    registry_resolve.add_argument("--role", required=True)
    registry_resolve.add_argument("--capability", action="append", default=[])

    source_registry = commands.add_parser(
        "source-registry",
        help="Read the immutable S1-S6 source registry and its opaque citations",
    )
    source_registry_sub = source_registry.add_subparsers(
        dest="source_registry_command",
        required=True,
    )
    source_registry_sub.add_parser("document")
    source_registry_entry = source_registry_sub.add_parser("entry")
    source_registry_entry.add_argument("source_id")
    source_registry_citation = source_registry_sub.add_parser("citation")
    source_registry_citation.add_argument("locator_id")
    source_registry_sub.add_parser("replay", aliases=["audit"])

    tag_registry = commands.add_parser(
        "tag-registry",
        help="Browse the immutable canonical Wisdom tag and facet registry",
    )
    tag_registry_sub = tag_registry.add_subparsers(
        dest="tag_registry_command",
        required=True,
    )
    tag_registry_sub.add_parser("document")
    tag_item = tag_registry_sub.add_parser("tag")
    tag_item.add_argument("tag_id")
    tag_category = tag_registry_sub.add_parser("category")
    tag_category.add_argument("category_id")
    tag_family = tag_registry_sub.add_parser("family")
    tag_family.add_argument("family_id")
    tag_alias = tag_registry_sub.add_parser("alias")
    tag_alias.add_argument("alias_id")
    tag_locator = tag_registry_sub.add_parser("locator")
    tag_locator.add_argument("locator_id")
    tag_resolve = tag_registry_sub.add_parser("resolve")
    tag_resolve.add_argument("value")
    tag_search = tag_registry_sub.add_parser("search")
    tag_search.add_argument("--query", "-q")
    tag_search.add_argument("--category")
    tag_search.add_argument("--family")
    tag_search.add_argument("--limit", type=int, default=500)
    tag_search.add_argument("--offset", type=int, default=0)
    tag_card = tag_registry_sub.add_parser("card")
    tag_card.add_argument("card_id")
    tag_registry_sub.add_parser("replay", aliases=["audit"])

    learning_taxonomy = commands.add_parser(
        "learning-taxonomy",
        help="Browse the frozen exact-Subdeck learning taxonomy",
    )
    learning_taxonomy_sub = learning_taxonomy.add_subparsers(
        dest="learning_taxonomy_command",
        required=True,
    )
    learning_taxonomy_sub.add_parser("document")
    learning_track = learning_taxonomy_sub.add_parser("track")
    learning_track.add_argument("track_id")
    learning_family = learning_taxonomy_sub.add_parser("family")
    learning_family.add_argument("family_id")
    learning_facet = learning_taxonomy_sub.add_parser("facet")
    learning_facet.add_argument("facet_id")
    learning_subdeck = learning_taxonomy_sub.add_parser("subdeck")
    learning_subdeck.add_argument("exact_subdeck_label")
    learning_card = learning_taxonomy_sub.add_parser("card")
    learning_card.add_argument("card_id")
    learning_taxonomy_sub.add_parser("replay")

    experience = commands.add_parser(
        "experience",
        help="Read, append, correct, replay, and recover Card Experience",
    )
    experience_sub = experience.add_subparsers(
        dest="experience_command",
        required=True,
    )

    def add_experience_scope(command: argparse.ArgumentParser) -> None:
        command.add_argument("project_id")
        command.add_argument("card_id")

    for name in ("tail", "projection", "health", "checkpoint"):
        add_experience_scope(experience_sub.add_parser(name))
    experience_list = experience_sub.add_parser("list")
    add_experience_scope(experience_list)
    experience_list.add_argument("--after-sequence", type=int, default=0)
    experience_list.add_argument("--exclude-legacy", action="store_true")
    experience_get = experience_sub.add_parser("get")
    add_experience_scope(experience_get)
    experience_get.add_argument("event_id")
    experience_append = experience_sub.add_parser("append")
    add_experience_scope(experience_append)
    experience_append.add_argument("request", help="Exact Experience append-v1 JSON string or path")
    for name in ("correct", "supersede"):
        mutation = experience_sub.add_parser(name)
        add_experience_scope(mutation)
        mutation.add_argument("event_id")
        mutation.add_argument("request", help=f"Exact Experience {name} append-v1 JSON string or path")
    for name in ("replay", "recover"):
        operation = experience_sub.add_parser(name)
        add_experience_scope(operation)
        operation.add_argument("--cursor", help="Validated checkpoint cursor JSON string or path")

    memory = commands.add_parser(
        "memory",
        help="Import, inspect, compact, and replay append-only memory",
    )
    memory_sub = memory.add_subparsers(dest="memory_command", required=True)
    memory_import = memory_sub.add_parser("import-codex")
    memory_import.add_argument("source")
    memory_import.add_argument("--title")
    memory_import.add_argument("--realm", default="real-interaction")
    memory_import.add_argument("--authority-scope", default="recorded-occurrence")
    memory_inventory = memory_sub.add_parser("inventory-codex")
    memory_inventory.add_argument("source_root", nargs="?", default=str(Path.home() / ".codex" / "sessions"))
    memory_inventory.add_argument("--minimum-messages", type=int, default=80)
    memory_inventory.add_argument("--maximum-messages", type=int, default=140)
    memory_inventory.add_argument("--limit", type=int, default=50)
    memory_coverage = memory_sub.add_parser("coverage")
    memory_coverage.add_argument("import_id")
    memory_list = memory_sub.add_parser("list")
    memory_list.add_argument("native_conversation_id")
    memory_list.add_argument("--offset", type=int, default=0)
    memory_list.add_argument("--limit", type=int, default=100)
    memory_show = memory_sub.add_parser("show")
    memory_show.add_argument("occurrence_id")
    memory_representations = memory_sub.add_parser("representations")
    memory_representations.add_argument("occurrence_id")
    memory_query = memory_sub.add_parser("query")
    memory_query.add_argument("query")
    memory_query.add_argument("--limit", type=int, default=20)
    memory_capsule = memory_sub.add_parser("capsule")
    memory_capsule.add_argument("request", help="Exact evidence capsule JSON string or path")
    memory_reconcile = memory_sub.add_parser("reconcile")
    memory_reconcile.add_argument("request", help="Typed assertion reconciliation JSON string or path")
    memory_reconciliation_show = memory_sub.add_parser("reconciliation-show")
    memory_reconciliation_show.add_argument("reconciliation_id")
    memory_artifact = memory_sub.add_parser("artifact")
    memory_artifact.add_argument("request", help="Exact memory artifact JSON string or path")
    memory_artifact_show = memory_sub.add_parser("artifact-show")
    memory_artifact_show.add_argument("artifact_id")
    memory_rgb_qualify = memory_sub.add_parser("rgb-qualify")
    memory_rgb_qualify.add_argument("request", help="Exact live RGB qualification request JSON string or path")
    memory_rgb_show = memory_sub.add_parser("rgb-qualification-show")
    memory_rgb_show.add_argument("qualification_id")
    memory_state_compile = memory_sub.add_parser("state-compile")
    memory_state_compile.add_argument("request", help="Exact structured perspective state request JSON string or path")
    memory_state_show = memory_sub.add_parser("state-show")
    memory_state_show.add_argument("state_id")
    memory_compact = memory_sub.add_parser("compact")
    memory_compact.add_argument("request", help="Exact recursive compaction node request JSON string or path")
    memory_compact_show = memory_sub.add_parser("compact-show")
    memory_compact_show.add_argument("node_id")
    memory_compact_invalidate = memory_sub.add_parser("compact-invalidate")
    memory_compact_invalidate.add_argument("request", help="Exact compaction invalidation request JSON string or path")
    memory_compact_expand = memory_sub.add_parser("compact-expand")
    memory_compact_expand.add_argument("request", help="Exact scoped compaction expansion request JSON string or path")
    memory_compact_evaluate = memory_sub.add_parser("compact-evaluate")
    memory_compact_evaluate.add_argument("request", help="Exact root-only versus retrieval evaluation request JSON string or path")
    memory_inheritance_packet = memory_sub.add_parser("inheritance-packet")
    memory_inheritance_packet.add_argument("request", help="Exact target-tokenized inheritance packet request JSON string or path")
    memory_inheritance_packet_show = memory_sub.add_parser("inheritance-packet-show")
    memory_inheritance_packet_show.add_argument("packet_id")
    memory_recollection = memory_sub.add_parser("recollection")
    memory_recollection.add_argument("request", help="Exact evidence-linked generated recollection request JSON string or path")
    memory_recollection_show = memory_sub.add_parser("recollection-show")
    memory_recollection_show.add_argument("generation_id")
    memory_inspector = memory_sub.add_parser("inspector")
    memory_inspector.add_argument("--project-id")
    memory_inheritance_lab = memory_sub.add_parser("inheritance-lab")
    memory_inheritance_lab.add_argument("--packet-id")
    memory_wisdom_specialists = memory_sub.add_parser("wisdom-specialists")
    memory_wisdom_specialists.add_argument("--project-id")
    memory_wisdom_specialists.add_argument(
        "--card-id", action="append", dest="card_ids",
        help="One to three exact Wisdom Card IDs; repeat for a bounded curriculum",
    )
    memory_sub.add_parser(
        "m6-status",
        help="Publish the deterministic multi-axis M6 implementation status",
    )
    memory_inspector_entries = memory_sub.add_parser("inspector-entries")
    memory_inspector_entries.add_argument("--target-type")
    memory_inspector_entries.add_argument("--target-id")
    memory_inspector_entries.add_argument("--limit", type=int, default=200)
    memory_inspector_entry = memory_sub.add_parser("inspector-entry")
    memory_inspector_entry.add_argument("request", help="Exact append-only inspector entry request JSON string or path")
    memory_inspector_entry.add_argument("--actor-id", default="human:authenticated-cli")
    memory_inspector_entry_show = memory_sub.add_parser("inspector-entry-show")
    memory_inspector_entry_show.add_argument("annotation_id")
    memory_sub.add_parser("bridge-map")
    memory_bridge_enqueue = memory_sub.add_parser("bridge-enqueue")
    memory_bridge_enqueue.add_argument("request", help="Exact portable memory bridge enqueue request JSON string or path")
    memory_bridge_ack = memory_sub.add_parser("bridge-ack")
    memory_bridge_ack.add_argument("request", help="Exact owner receiver receipt request JSON string or path")
    memory_bridge_revoke = memory_sub.add_parser("bridge-revoke")
    memory_bridge_revoke.add_argument("request", help="Exact bridge revocation request JSON string or path")
    memory_bridge_show = memory_sub.add_parser("bridge-show")
    memory_bridge_show.add_argument("outbox_id")
    memory_bridge_cursor = memory_sub.add_parser("bridge-cursor")
    memory_bridge_cursor.add_argument("bridge_id")
    memory_sub.add_parser("bridge-replay")
    memory_packet = memory_sub.add_parser("packet")
    memory_packet.add_argument("request", help="Exact orientation packet request JSON string or path")
    memory_sub.add_parser("doctor")
    memory_sub.add_parser("audit")
    memory_sub.add_parser("export")
    memory_export_verify = memory_sub.add_parser("export-verify")
    memory_export_verify.add_argument("manifest", help="Portable manifest JSON string or path")
    memory_sub.add_parser("rebuild-verify")
    memory_sub.add_parser("rollback-verify")
    memory_benchmark = memory_sub.add_parser("benchmark")
    memory_benchmark.add_argument(
        "profiles",
        nargs="+",
        choices=tuple(OFFICIAL_PROFILES),
        help="One or more official body-free benchmark profiles",
    )
    memory_benchmark.add_argument("--work-root")
    memory_sub.add_parser("replay")

    evidence = commands.add_parser(
        "evidence-anchor",
        help="Create, rebase, review, replay, and recover sealed evidence anchors",
    )
    evidence_sub = evidence.add_subparsers(
        dest="evidence_anchor_command",
        required=True,
    )
    evidence_create = evidence_sub.add_parser("create")
    evidence_create.add_argument("project_id")
    evidence_create.add_argument("request", help="Exact evidence anchor creation JSON string or path")
    for name in ("get", "current", "replay"):
        operation = evidence_sub.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("anchor_id")
    evidence_rebase_propose = evidence_sub.add_parser("rebase-propose")
    evidence_rebase_propose.add_argument("project_id")
    evidence_rebase_propose.add_argument("anchor_id")
    evidence_rebase_propose.add_argument("request", help="Exact evidence rebase JSON string or path")
    for name in ("rebase-get", "rebase-replay"):
        operation = evidence_sub.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("anchor_id")
        operation.add_argument("rebase_id")
    evidence_review_append = evidence_sub.add_parser("review-append")
    evidence_review_append.add_argument("project_id")
    evidence_review_append.add_argument("anchor_id")
    evidence_review_append.add_argument("rebase_id")
    evidence_review_append.add_argument("request", help="Exact human rebase review JSON string or path")
    for name in ("review-get", "review-replay"):
        operation = evidence_sub.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("anchor_id")
        operation.add_argument("rebase_id")
        operation.add_argument("review_id")
    evidence_recover = evidence_sub.add_parser("recover")
    evidence_recover.add_argument("project_id")

    causality = commands.add_parser(
        "causality",
        help="Append, inspect, replay, and recover sealed non-canon causal graphs",
    )
    causality_sub = causality.add_subparsers(
        dest="causality_command",
        required=True,
    )
    causality_append = causality_sub.add_parser("append")
    causality_append.add_argument("project_id")
    causality_append.add_argument(
        "request",
        help="Closed causality append material JSON string or path; actor and authority are server-owned",
    )
    causality_list = causality_sub.add_parser("list")
    causality_list.add_argument("project_id")
    for name in ("get", "replay", "recover"):
        operation = causality_sub.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("graph_id")

    blind = commands.add_parser(
        "blind-evaluation",
        help="Create audience profiles and run delayed-unblinding A/B review",
    )
    blind_sub = blind.add_subparsers(
        dest="blind_evaluation_command",
        required=True,
    )
    blind_profile_create = blind_sub.add_parser("profile-create")
    blind_profile_create.add_argument("project_id")
    blind_profile_create.add_argument(
        "request",
        help="Closed reader-profile creation JSON string or path",
    )
    blind_profile_list = blind_sub.add_parser("profile-list")
    blind_profile_list.add_argument("project_id")
    blind_profile_show = blind_sub.add_parser("profile-show")
    blind_profile_show.add_argument("project_id")
    blind_profile_show.add_argument("profile_id")
    blind_profile_revise = blind_sub.add_parser("profile-revise")
    blind_profile_revise.add_argument("project_id")
    blind_profile_revise.add_argument("profile_id")
    blind_profile_revise.add_argument(
        "request",
        help="Closed reader-profile revision JSON string or path",
    )
    blind_session_create = blind_sub.add_parser("session-create")
    blind_session_create.add_argument("project_id")
    blind_session_create.add_argument(
        "request",
        help="Closed blind-session creation JSON string or path",
    )
    blind_session_list = blind_sub.add_parser("session-list")
    blind_session_list.add_argument("project_id")
    for name in ("session-show", "packet", "replay"):
        operation = blind_sub.add_parser(name)
        operation.add_argument("project_id")
        operation.add_argument("session_id")
    blind_result_submit = blind_sub.add_parser("result-submit")
    blind_result_submit.add_argument("project_id")
    blind_result_submit.add_argument("session_id")
    blind_result_submit.add_argument(
        "request",
        help="Closed grounded role-result JSON string or path",
    )
    blind_seal = blind_sub.add_parser("seal")
    blind_seal.add_argument("project_id")
    blind_seal.add_argument("session_id")
    blind_seal.add_argument(
        "request",
        help="Closed seal JSON string or path",
    )

    avatar = commands.add_parser("avatar-executor")
    avatar_sub = avatar.add_subparsers(dest="avatar_executor_command", required=True)
    avatar_status = avatar_sub.add_parser("status")
    avatar_status.add_argument("--probe", action="store_true")
    avatar_sub.add_parser("bindings")
    avatar_bind = avatar_sub.add_parser("bind")
    avatar_bind.add_argument("agent_id")
    avatar_bind.add_argument("--role", required=True)
    avatar_bind.add_argument("--profile", required=True)
    avatar_bind.add_argument("--endpoint", default="http://127.0.0.1:8642")
    avatar_bind.add_argument("--model")
    avatar_bind.add_argument("--capability", required=True)
    avatar_bind.add_argument("--provider-version", required=True)
    avatar_bind.add_argument("--model-version", required=True)
    avatar_bind.add_argument("--registry-sequence", type=int, default=0)
    avatar_bind.add_argument("--allow-toolset", action="append", default=[])
    avatar_bind.add_argument("--profile-attestation", required=True, help="Strict attestation JSON string or path")
    avatar_disable = avatar_sub.add_parser("disable")
    avatar_disable.add_argument("agent_id")
    avatar_disable.add_argument("--role", required=True)
    avatar_start = avatar_sub.add_parser("start")
    avatar_start.add_argument("request", help="Avatar provider request JSON string or path")
    avatar_start.add_argument("--timeout", type=int, default=180)
    avatar_start.add_argument("--fallback-policy", choices=["none", "explicit-only"], default="none")
    avatar_show = avatar_sub.add_parser("show")
    avatar_show.add_argument("job_id")
    avatar_show.add_argument("--history", action="store_true")
    avatar_events = avatar_sub.add_parser("events")
    avatar_events.add_argument("job_id")
    avatar_events.add_argument("--after", type=int, default=0)
    avatar_sync = avatar_sub.add_parser("sync-events")
    avatar_sync.add_argument("job_id")
    avatar_sync.add_argument("--timeout", type=float)
    avatar_refresh = avatar_sub.add_parser("refresh")
    avatar_refresh.add_argument("job_id")
    avatar_approve = avatar_sub.add_parser("approve")
    avatar_approve.add_argument("job_id")
    avatar_approve.add_argument("choice", choices=["once", "deny"])
    avatar_cancel = avatar_sub.add_parser("cancel")
    avatar_cancel.add_argument("job_id")
    avatar_replay = avatar_sub.add_parser("replay")
    avatar_replay.add_argument("job_id")

    card_quality = commands.add_parser(
        "card-quality",
        help="Evaluate Card-routing and protocol artifacts against the quality gate",
    )
    card_quality.add_argument("--suite", help="Quality-suite JSON string or path; defaults to the built-in reference suite")
    card_quality.add_argument("--thresholds", help="Optional thresholds JSON string or path")

    semantic_quality = commands.add_parser(
        "semantic-quality",
        help="Evaluate, inspect, or replay the body-free semantic extraction quality gate",
    )
    semantic_quality_sub = semantic_quality.add_subparsers(
        dest="semantic_quality_command",
        required=True,
    )
    semantic_quality_evaluate = semantic_quality_sub.add_parser("evaluate")
    semantic_quality_evaluate.add_argument("suite", help="Synthetic public suite JSON string or path")
    semantic_quality_evaluate.add_argument(
        "--thresholds",
        help="Optional strict threshold profile JSON string or path",
    )
    semantic_quality_sub.add_parser("reference")
    semantic_quality_replay = semantic_quality_sub.add_parser("replay")
    semantic_quality_replay.add_argument("report", help="Reference report JSON string or path")

    import_cards = commands.add_parser("import-cards")
    import_cards.add_argument("path", nargs="?", default=str(DEFAULT_CATALOG))

    cards = commands.add_parser("cards")
    cards.add_argument("--deck")
    cards.add_argument("--query")
    cards.add_argument("--limit", type=int, default=500)

    card = commands.add_parser("card")
    card.add_argument("card_id")
    commands.add_parser("validate-cards")
    verify_card_source = commands.add_parser("verify-card-source")
    verify_card_source.add_argument("path", nargs="?", default=str(DEFAULT_CATALOG))

    wisdom_candidates = commands.add_parser("wisdom-candidates")
    wisdom_candidate_sub = wisdom_candidates.add_subparsers(dest="wisdom_candidate_command", required=True)
    wisdom_candidate_propose = wisdom_candidate_sub.add_parser("propose")
    wisdom_candidate_propose.add_argument("request", help="Closed proposal request JSON string or path")
    wisdom_candidate_get = wisdom_candidate_sub.add_parser("get")
    wisdom_candidate_get.add_argument("candidate_id")
    wisdom_candidate_list = wisdom_candidate_sub.add_parser("list")
    wisdom_candidate_list.add_argument("--card-id")
    wisdom_candidate_list.add_argument("--limit", type=int, default=200)
    wisdom_candidate_decide = wisdom_candidate_sub.add_parser("decide")
    wisdom_candidate_decide.add_argument("request", help="Closed human decision request JSON string or path")
    wisdom_candidate_replay = wisdom_candidate_sub.add_parser("replay")
    wisdom_candidate_replay.add_argument("candidate_id")

    bundles = commands.add_parser("activation-bundles")
    bundles.add_argument("--query")
    bundles.add_argument("--status")
    bundles.add_argument("--retrieve", help="Comma-separated explicit bundle IDs")
    bundles.add_argument("--role", choices=["primary", "companion", "sentinel"])

    relationships = commands.add_parser("card-relationships")
    relationships.add_argument("--relation", choices=[
        "requires", "recommended_precheck", "informs", "protects", "related", "reciprocal_system",
    ])
    relationships.add_argument("--source-card")
    relationships.add_argument("--target-card")

    dependency_gate = commands.add_parser("card-dependency-gate")
    dependency_gate.add_argument("card_ids", help="Comma-separated Card IDs to schedule")
    dependency_gate.add_argument("--satisfied", default="", help="Comma-separated already satisfied Card IDs")

    project = commands.add_parser("project")
    project_sub = project.add_subparsers(dest="project_command", required=True)
    project_sub.add_parser("list")
    create = project_sub.add_parser("create")
    create.add_argument("name")
    create.add_argument("--kind", default="novel")
    create.add_argument("--constitution", help="JSON string or path")
    show = project_sub.add_parser("show")
    show.add_argument("project_id")

    ingest = commands.add_parser("ingest")
    ingest.add_argument("project_id")
    ingest.add_argument(
        "path",
        help="Local TXT, Markdown, DOCX, EPUB, Fountain, FDX, .scriv, or .scrivx source",
    )

    distill = commands.add_parser("distill")
    distill.add_argument("project_id")
    distill.add_argument("--version")

    semantic_plan = commands.add_parser("semantic-distill-plan")
    semantic_plan.add_argument("project_id")
    semantic_plan.add_argument("--version")
    semantic_plan.add_argument("--unit-type", choices=["book", "part", "chapter", "scene", "beat", "span"], default="scene")

    semantic_run = commands.add_parser("semantic-distill-run")
    semantic_run.add_argument("project_id")
    semantic_run.add_argument("--version")
    semantic_run.add_argument("--unit")
    semantic_run.add_argument("--unit-type", choices=["book", "part", "chapter", "scene", "beat", "span"], default="scene")
    semantic_run.add_argument("--verify-provider", action="store_true")

    incremental_plan = commands.add_parser("semantic-distill-incremental-plan")
    incremental_plan.add_argument("project_id")
    incremental_plan.add_argument("--version")
    incremental_plan.add_argument("--base-version")
    incremental_plan.add_argument("--unit-type", choices=["book", "part", "chapter", "scene", "beat", "span"], default="scene")

    incremental_run = commands.add_parser("semantic-distill-incremental-run")
    incremental_run.add_argument("project_id")
    incremental_run.add_argument("--version")
    incremental_run.add_argument("--base-version")
    incremental_run.add_argument("--unit-type", choices=["book", "part", "chapter", "scene", "beat", "span"], default="scene")
    incremental_run.add_argument("--verify-provider", action="store_true")

    incremental_show = commands.add_parser("semantic-distill-incremental-show")
    incremental_show.add_argument("run_id")

    incremental_replay = commands.add_parser("semantic-distill-incremental-replay")
    incremental_replay.add_argument("run_id")

    incremental_recover = commands.add_parser("semantic-distill-incremental-recover")
    incremental_recover.add_argument("project_id")

    semantic_candidates = commands.add_parser("semantic-candidates")
    semantic_candidates.add_argument("project_id")
    semantic_candidates.add_argument("--kind", choices=["entity", "relationship", "causal", "chronology", "reader-effect", "world-system"])
    semantic_candidates.add_argument("--review-status", choices=["pending-human-review", "confirmed-candidate-not-canon", "rejected", "deferred", "needs-revision"])
    semantic_candidates.add_argument("--version")
    semantic_candidates.add_argument("--unit")
    semantic_candidates.add_argument("--all-versions", action="store_true")
    semantic_candidates.add_argument("--history", action="store_true")
    semantic_candidates.add_argument("--limit", type=int, default=500)

    semantic_show = commands.add_parser("semantic-candidate-show")
    semantic_show.add_argument("project_id")
    semantic_show.add_argument("revision_id")

    semantic_review = commands.add_parser("semantic-candidate-review")
    semantic_review.add_argument("project_id")
    semantic_review.add_argument("revision_id")
    semantic_review.add_argument("decision", choices=REVIEW_DECISIONS)
    semantic_review.add_argument("--rationale", required=True)
    semantic_review.add_argument("--expected-decision")

    semantic_replay = commands.add_parser("semantic-distillation-replay")
    semantic_replay.add_argument("batch_id")

    semantic_recover = commands.add_parser("semantic-distillation-recover")
    semantic_recover.add_argument("project_id")

    semantic_workbench = commands.add_parser(
        "semantic-review",
        help="Review Story Object, relationship, semantic, and Card-answer candidates",
    )
    semantic_workbench_sub = semantic_workbench.add_subparsers(
        dest="semantic_review_command",
        required=True,
    )
    semantic_workbench_queue = semantic_workbench_sub.add_parser("queue")
    semantic_workbench_queue.add_argument("project_id")
    semantic_workbench_queue.add_argument("--candidate-class", choices=CANDIDATE_CLASSES)
    semantic_workbench_queue.add_argument("--story-object-type")
    semantic_workbench_queue.add_argument("--relationship-type")
    semantic_workbench_queue.add_argument(
        "--review-status",
        choices=[
            "pending-human-review",
            "accepted-non-canon",
            "rejected",
            "corrected",
            "merged",
            "split",
            "superseded",
        ],
    )
    semantic_workbench_queue.add_argument("--source-kind", choices=SOURCE_KINDS)
    semantic_workbench_queue.add_argument("--current-version-only", action="store_true")
    semantic_workbench_append = semantic_workbench_sub.add_parser("append")
    semantic_workbench_append.add_argument("project_id")
    semantic_workbench_append.add_argument("request", help="Closed semantic review command JSON string or path")
    semantic_workbench_append.add_argument("--actor", default=REVISION_HUMAN_ACTOR)
    semantic_workbench_replay = semantic_workbench_sub.add_parser("replay")
    semantic_workbench_replay.add_argument("project_id")
    semantic_workbench_replay.add_argument("review_id")
    semantic_workbench_recover = semantic_workbench_sub.add_parser("recover")
    semantic_workbench_recover.add_argument("project_id")

    card_answer_plan = commands.add_parser("card-answer-plan")
    card_answer_plan.add_argument("project_id")
    card_answer_plan.add_argument("--version")
    card_answer_plan.add_argument("--unit", action="append")
    card_answer_plan.add_argument("--cards-per-request", type=int, default=20)
    card_answer_plan.add_argument("--verify-provider", action="store_true")

    card_answer_run = commands.add_parser("card-answer-run")
    card_answer_run.add_argument("project_id")
    card_answer_run.add_argument("--version")
    card_answer_run.add_argument("--unit", action="append")
    card_answer_run.add_argument("--cards-per-request", type=int, default=20)
    card_answer_run.add_argument("--verify-provider", action="store_true")

    card_answer_coverage = commands.add_parser("card-answer-coverage")
    card_answer_coverage.add_argument("project_id")
    card_answer_coverage.add_argument("--version")
    card_answer_coverage.add_argument(
        "--status",
        choices=[
            "supported", "conflicting", "insufficient-evidence", "unknown",
            "not-applicable", "not-yet-evaluated",
        ],
    )
    card_answer_coverage.add_argument(
        "--view",
        choices=["all", "unknown", "coverage-debt", "exploration-priority"],
        default="all",
    )
    card_answer_coverage.add_argument("--activation-bundle")
    card_answer_coverage.add_argument("--deck")
    card_answer_coverage.add_argument("--subdeck")
    card_answer_coverage.add_argument("--tag")

    storyboard_inputs = commands.add_parser("storyboard-generation-inputs")
    storyboard_inputs.add_argument("project_id")

    storyboard_generate = commands.add_parser("storyboard-generate")
    storyboard_generate.add_argument("project_id")
    storyboard_generate.add_argument("generation_key")
    storyboard_generate.add_argument("--source-unit", action="append", required=True)
    storyboard_generate.add_argument("--semantic-candidate", action="append", required=True)
    storyboard_generate.add_argument("--card-run", action="append", required=True)
    storyboard_generate.add_argument("--verify-provider", action="store_true")

    add_storyboard_workbench_parser(commands)
    add_media_handoff_parser(commands)
    add_avatar_council_parser(commands)

    reverse_outline = commands.add_parser(
        "reverse-outline",
        help="Inspect source-synchronized Scene/Beat cards and reversible reorder plans",
    )
    reverse_outline_sub = reverse_outline.add_subparsers(
        dest="reverse_outline_command",
        required=True,
    )
    reverse_outline_show = reverse_outline_sub.add_parser("show")
    reverse_outline_show.add_argument("project_id")
    reverse_outline_plan_list = reverse_outline_sub.add_parser("plan-list")
    reverse_outline_plan_list.add_argument("project_id")
    reverse_outline_plan_create = reverse_outline_sub.add_parser("plan-create")
    reverse_outline_plan_create.add_argument("project_id")
    reverse_outline_plan_create.add_argument("request", help="Closed plan request JSON string or path")
    reverse_outline_plan_create.add_argument("--actor", default="human:operator")
    reverse_outline_plan_show = reverse_outline_sub.add_parser("plan-show")
    reverse_outline_plan_show.add_argument("project_id")
    reverse_outline_plan_show.add_argument("plan_id")
    reverse_outline_plan_replay = reverse_outline_sub.add_parser("plan-replay")
    reverse_outline_plan_replay.add_argument("project_id")
    reverse_outline_plan_replay.add_argument("plan_id")
    reverse_outline_plan_action = reverse_outline_sub.add_parser("plan-action")
    reverse_outline_plan_action.add_argument("project_id")
    reverse_outline_plan_action.add_argument("plan_id")
    reverse_outline_plan_action.add_argument("request", help="Closed undo/cancel event request JSON string or path")
    reverse_outline_plan_action.add_argument("--actor", default="human:operator")

    revision_pass = commands.add_parser("revision-pass")
    revision_pass_sub = revision_pass.add_subparsers(dest="revision_pass_command", required=True)
    pass_ids = [item["passId"] for item in CANONICAL_PASSES]
    revision_status = revision_pass_sub.add_parser("status")
    revision_status.add_argument("project_id")
    revision_start = revision_pass_sub.add_parser("start")
    revision_start.add_argument("project_id")
    revision_start.add_argument("--pass", dest="pass_id", choices=pass_ids, default="macro-architecture")
    revision_transition = revision_pass_sub.add_parser("transition")
    revision_transition.add_argument("project_id")
    revision_transition.add_argument("to_pass_id", choices=pass_ids)
    revision_transition.add_argument("--expected-transition", required=True)
    revision_transition.add_argument("--reason", required=True)
    revision_transition.add_argument("--rebase", action="store_true")
    revision_evaluate = revision_pass_sub.add_parser("evaluate")
    revision_evaluate.add_argument("project_id")
    revision_evaluate.add_argument("request", help="Workbench evaluation JSON string or path")
    revision_history = revision_pass_sub.add_parser("history")
    revision_history.add_argument("project_id")
    revision_history.add_argument("--without-decisions", action="store_true")
    revision_replay = revision_pass_sub.add_parser("replay")
    revision_replay.add_argument("project_id")
    revision_replay.add_argument("evaluation_id")
    revision_recover = revision_pass_sub.add_parser("recover")
    revision_recover.add_argument("project_id")

    opportunity = commands.add_parser(
        "opportunity",
        help="Inspect and append Observed-to-Validated opportunity workflow decisions",
    )
    opportunity_sub = opportunity.add_subparsers(dest="opportunity_command", required=True)
    opportunity_status = opportunity_sub.add_parser("status")
    opportunity_status.add_argument("project_id")
    opportunity_show = opportunity_sub.add_parser("show")
    opportunity_show.add_argument("project_id")
    opportunity_show.add_argument("ticket_id")
    opportunity_transition = opportunity_sub.add_parser("transition")
    opportunity_transition.add_argument("project_id")
    opportunity_transition.add_argument("ticket_id")
    opportunity_transition.add_argument("to_state", choices=OPPORTUNITY_STATES)
    opportunity_transition.add_argument("--reason", required=True)
    opportunity_transition.add_argument("--priority", type=float)
    opportunity_transition.add_argument("--expected-tail")
    opportunity_transition.add_argument("--actor", default="human:operator")
    opportunity_recover = opportunity_sub.add_parser("recover")
    opportunity_recover.add_argument("project_id")

    revision_control = commands.add_parser(
        "revision-control",
        help="Manage immutable manuscript branches and explicit accepted-head decisions",
    )
    revision_control_sub = revision_control.add_subparsers(
        dest="revision_control_command",
        required=True,
    )

    def add_revision_expected_head(command: argparse.ArgumentParser) -> None:
        command.add_argument("--expected-head-version", required=True)
        command.add_argument("--expected-head-digest", required=True)

    revision_head = revision_control_sub.add_parser("head")
    revision_head.add_argument("project_id")
    revision_branch_list = revision_control_sub.add_parser("branch-list")
    revision_branch_list.add_argument("project_id")
    revision_branch_create = revision_control_sub.add_parser("branch-create")
    revision_branch_create.add_argument("project_id")
    revision_branch_create.add_argument("branch_id")
    revision_branch_create.add_argument("branch_key")
    revision_branch_create.add_argument("--baseline-snapshot", required=True)
    add_revision_expected_head(revision_branch_create)
    revision_branch_show = revision_control_sub.add_parser("branch-show")
    revision_branch_show.add_argument("project_id")
    revision_branch_show.add_argument("branch_id")
    revision_branch_show.add_argument("--without-diffs", action="store_true")
    revision_diff_propose = revision_control_sub.add_parser("diff-propose")
    revision_diff_propose.add_argument("project_id")
    revision_diff_propose.add_argument("branch_id")
    revision_diff_propose.add_argument("diff_id")
    revision_diff_propose.add_argument("--target-snapshot", required=True)
    revision_diff_propose.add_argument("--diff-reference", required=True)
    revision_diff_propose.add_argument("--expected-parent-diff")
    revision_diff_propose.add_argument("--scope", required=True, help="Closed scope JSON or path")
    revision_diff_propose.add_argument(
        "--affected-story-object",
        action="append",
        required=True,
        help="Project-owned story-object ID; repeat or comma-separate",
    )
    revision_diff_propose.add_argument(
        "--semantic-summary",
        required=True,
        help="Closed semantic diff summary JSON or path",
    )
    add_revision_expected_head(revision_diff_propose)
    revision_diff_show = revision_control_sub.add_parser("diff-show")
    revision_diff_show.add_argument("project_id")
    revision_diff_show.add_argument("diff_id")
    revision_diff_replay = revision_control_sub.add_parser("diff-replay")
    revision_diff_replay.add_argument("project_id")
    revision_diff_replay.add_argument("diff_id")
    revision_rollback_propose = revision_control_sub.add_parser("rollback-propose")
    revision_rollback_propose.add_argument("project_id")
    revision_rollback_propose.add_argument("rollback_id")
    revision_rollback_propose.add_argument("target_version_id")
    revision_rollback_propose.add_argument("--target-snapshot", required=True)
    revision_rollback_propose.add_argument("--reason", required=True)
    add_revision_expected_head(revision_rollback_propose)
    revision_rollback_show = revision_control_sub.add_parser("rollback-show")
    revision_rollback_show.add_argument("project_id")
    revision_rollback_show.add_argument("rollback_id")
    revision_decide = revision_control_sub.add_parser("decide")
    revision_decide.add_argument("project_id")
    revision_decide.add_argument("decision_id")
    revision_decide.add_argument("proposal_type", choices=["branch-diff", "rollback"])
    revision_decide.add_argument("proposal_id")
    revision_decide.add_argument("decision", choices=["accept", "reject"])
    revision_decide.add_argument("--expected-decision-id")
    revision_decide.add_argument("--expected-decision-digest")
    revision_decide.add_argument("--rationale", required=True)
    add_revision_expected_head(revision_decide)
    revision_decision_show = revision_control_sub.add_parser("decision-show")
    revision_decision_show.add_argument("project_id")
    revision_decision_show.add_argument("decision_id")
    revision_history = revision_control_sub.add_parser("history")
    revision_history.add_argument("project_id")
    revision_history.add_argument("--after-sequence", type=int, default=0)
    revision_history.add_argument("--limit", type=int, default=500)
    revision_recover = revision_control_sub.add_parser("recover", aliases=["verify"])
    revision_recover.add_argument("project_id")

    patch_preview = commands.add_parser(
        "patch-preview",
        help="Create and inspect exact, proposal-only prose and story-state impact previews",
    )
    patch_preview_sub = patch_preview.add_subparsers(
        dest="patch_preview_command",
        required=True,
    )
    patch_preview_template = patch_preview_sub.add_parser("template")
    patch_preview_template.add_argument("project_id")
    patch_preview_template.add_argument("diff_id")
    patch_preview_list = patch_preview_sub.add_parser("list")
    patch_preview_list.add_argument("project_id")
    patch_preview_create = patch_preview_sub.add_parser("create")
    patch_preview_create.add_argument("project_id")
    patch_preview_create.add_argument("request", help="Closed create request JSON string or path")
    patch_preview_show = patch_preview_sub.add_parser("show")
    patch_preview_show.add_argument("project_id")
    patch_preview_show.add_argument("proposal_id")
    patch_preview_show.add_argument("--revision")
    patch_preview_revise = patch_preview_sub.add_parser("revise")
    patch_preview_revise.add_argument("project_id")
    patch_preview_revise.add_argument("proposal_id")
    patch_preview_revise.add_argument("request", help="Closed append-only revision request JSON string or path")
    patch_preview_replay = patch_preview_sub.add_parser("replay")
    patch_preview_replay.add_argument("project_id")
    patch_preview_replay.add_argument("proposal_id")

    partial_merge = commands.add_parser(
        "partial-merge",
        help="Record explicit human accept/discard decisions for exact Patch Preview spans",
    )
    partial_merge_sub = partial_merge.add_subparsers(
        dest="partial_merge_command",
        required=True,
    )
    partial_merge_template = partial_merge_sub.add_parser("template")
    partial_merge_template.add_argument("project_id")
    partial_merge_template.add_argument("patch_preview_proposal_id")
    partial_merge_list = partial_merge_sub.add_parser("list")
    partial_merge_list.add_argument("project_id")
    partial_merge_create = partial_merge_sub.add_parser("create")
    partial_merge_create.add_argument("project_id")
    partial_merge_create.add_argument(
        "request",
        help="Closed partial-merge create request JSON string or path",
    )
    partial_merge_show = partial_merge_sub.add_parser("show")
    partial_merge_show.add_argument("project_id")
    partial_merge_show.add_argument("partial_merge_id")
    partial_merge_show.add_argument("--revision")
    partial_merge_revise = partial_merge_sub.add_parser("revise")
    partial_merge_revise.add_argument("project_id")
    partial_merge_revise.add_argument("partial_merge_id")
    partial_merge_revise.add_argument(
        "request",
        help="Closed append-only partial-merge revision request JSON string or path",
    )
    partial_merge_replay = partial_merge_sub.add_parser("replay")
    partial_merge_replay.add_argument("project_id")
    partial_merge_replay.add_argument("partial_merge_id")
    partial_merge_recover = partial_merge_sub.add_parser("recover")
    partial_merge_recover.add_argument("project_id")
    partial_merge_accept = partial_merge_sub.add_parser(
        "accept",
        help="Materialize and explicitly accept one current reviewed partial Writer subset",
    )
    partial_merge_accept.add_argument("project_id")
    partial_merge_accept.add_argument("partial_merge_id")
    partial_merge_accept.add_argument(
        "request",
        help="Closed partial-merge acceptance request JSON string or path",
    )
    partial_merge_acceptance_show = partial_merge_sub.add_parser("acceptance-show")
    partial_merge_acceptance_show.add_argument("project_id")
    partial_merge_acceptance_show.add_argument("acceptance_id")
    partial_merge_acceptance_replay = partial_merge_sub.add_parser("acceptance-replay")
    partial_merge_acceptance_replay.add_argument("project_id")
    partial_merge_acceptance_replay.add_argument("acceptance_id")
    partial_merge_acceptance_recover = partial_merge_sub.add_parser("acceptance-recover")
    partial_merge_acceptance_recover.add_argument("project_id")
    acceptance_sentinel_template = partial_merge_sub.add_parser(
        "acceptance-sentinel-template"
    )
    acceptance_sentinel_template.add_argument("project_id")
    acceptance_sentinel_template.add_argument("acceptance_id")
    acceptance_sentinel_append = partial_merge_sub.add_parser(
        "acceptance-sentinel-append"
    )
    acceptance_sentinel_append.add_argument("project_id")
    acceptance_sentinel_append.add_argument("acceptance_id")
    acceptance_sentinel_append.add_argument(
        "command",
        help="Closed partial-derived Sentinel command JSON string or path",
    )
    acceptance_sentinel_replay = partial_merge_sub.add_parser(
        "acceptance-sentinel-replay"
    )
    acceptance_sentinel_replay.add_argument("project_id")
    acceptance_sentinel_replay.add_argument("acceptance_id")
    acceptance_orphans = partial_merge_sub.add_parser("acceptance-orphans")
    acceptance_orphans.add_argument("project_id")
    acceptance_orphan_dispose = partial_merge_sub.add_parser(
        "acceptance-orphan-dispose"
    )
    acceptance_orphan_dispose.add_argument("project_id")
    acceptance_orphan_dispose.add_argument(
        "request",
        help="Closed preserve-inert orphan disposition request JSON string or path",
    )

    writer_generation = commands.add_parser(
        "writer-generation",
        help="Generate verified, proposal-only prose variants within an accepted Patch Preview",
    )
    writer_generation_sub = writer_generation.add_subparsers(
        dest="writer_generation_command",
        required=True,
    )
    writer_generation_template = writer_generation_sub.add_parser("template")
    writer_generation_template.add_argument("project_id")
    writer_generation_template.add_argument("revision_transaction_id")
    writer_generation_template.add_argument("accepted_proposal_id")
    writer_generation_template.add_argument("patch_preview_proposal_id")
    writer_generation_template.add_argument("patch_preview_revision_id")
    writer_generation_generate = writer_generation_sub.add_parser("generate")
    writer_generation_generate.add_argument("project_id")
    writer_generation_generate.add_argument(
        "request",
        help="Closed Writer generation command JSON string or path",
    )
    writer_generation_generate.add_argument(
        "--verify-provider",
        action="store_true",
        help="Run the selected provider's exact Writer-generation canary before generation",
    )
    writer_generation_list = writer_generation_sub.add_parser("list")
    writer_generation_list.add_argument("project_id")
    writer_generation_show = writer_generation_sub.add_parser("show")
    writer_generation_show.add_argument("project_id")
    writer_generation_show.add_argument("generation_id")
    writer_generation_replay = writer_generation_sub.add_parser("replay")
    writer_generation_replay.add_argument("project_id")
    writer_generation_replay.add_argument("generation_id")
    writer_generation_recover = writer_generation_sub.add_parser("recover")
    writer_generation_recover.add_argument("project_id")

    continuity_sentinel = commands.add_parser(
        "continuity-sentinel",
        help="Assess exact Writer variants across modular story state and canon before merge review",
    )
    continuity_sentinel_sub = continuity_sentinel.add_subparsers(
        dest="continuity_sentinel_command",
        required=True,
    )
    continuity_sentinel_template = continuity_sentinel_sub.add_parser("template")
    continuity_sentinel_template.add_argument("project_id")
    continuity_sentinel_template.add_argument("writer_variant_id")
    continuity_sentinel_list = continuity_sentinel_sub.add_parser("list")
    continuity_sentinel_list.add_argument("project_id")
    continuity_sentinel_show = continuity_sentinel_sub.add_parser("show")
    continuity_sentinel_show.add_argument("project_id")
    continuity_sentinel_show.add_argument("sentinel_id")
    continuity_sentinel_show.add_argument("--revision")
    continuity_sentinel_append = continuity_sentinel_sub.add_parser("append")
    continuity_sentinel_append.add_argument("project_id")
    continuity_sentinel_append.add_argument(
        "request",
        help="Closed Continuity Sentinel command JSON string or path",
    )
    continuity_sentinel_replay = continuity_sentinel_sub.add_parser("replay")
    continuity_sentinel_replay.add_argument("project_id")
    continuity_sentinel_replay.add_argument("sentinel_id")
    continuity_sentinel_recover = continuity_sentinel_sub.add_parser("recover")
    continuity_sentinel_recover.add_argument("project_id")

    content_artifact = commands.add_parser(
        "content-artifact",
        help="Store and retrieve immutable manuscript snapshots and diffs",
    )
    content_artifact_sub = content_artifact.add_subparsers(
        dest="content_artifact_command",
        required=True,
    )

    def add_content_put_arguments(command: argparse.ArgumentParser) -> None:
        command.add_argument("project_id")
        source = command.add_mutually_exclusive_group(required=True)
        source.add_argument("--text", help="Exact UTF-8 artifact text")
        source.add_argument("--file", help="Explicit local file to read")
        command.add_argument("--media-type")
        command.add_argument("--encoding", choices=["utf-8"])
        command.add_argument("--owner-type", choices=OWNER_TYPES, default="project")
        command.add_argument("--owner-id")
        command.add_argument("--relation")
        command.add_argument("--attributes", help="Artifact attributes JSON string or path")
        command.add_argument("--reference-id")
        command.add_argument("--expected-digest")
        command.add_argument("--actor-id", default="human:operator")

    artifact_snapshot = content_artifact_sub.add_parser("put-snapshot")
    add_content_put_arguments(artifact_snapshot)
    artifact_diff = content_artifact_sub.add_parser("put-diff")
    add_content_put_arguments(artifact_diff)
    artifact_diff.add_argument("--base-digest", required=True)
    artifact_diff.add_argument("--target-digest", required=True)
    artifact_diff.add_argument("--change-summary")

    artifact_list = content_artifact_sub.add_parser("list")
    artifact_list.add_argument("project_id")
    artifact_list.add_argument(
        "--kind",
        dest="artifact_kind",
        choices=["manuscript-snapshot", "manuscript-diff"],
    )
    artifact_list.add_argument("--owner-type", choices=OWNER_TYPES)
    artifact_list.add_argument("--owner-id")
    artifact_list.add_argument("--relation")
    artifact_list.add_argument("--limit", type=int, default=10_000)

    artifact_inspect = content_artifact_sub.add_parser("inspect", aliases=["show"])
    artifact_inspect.add_argument("project_id")
    artifact_inspect.add_argument("reference_id")
    artifact_read = content_artifact_sub.add_parser("read")
    artifact_read.add_argument("project_id")
    artifact_read.add_argument("reference_id")
    artifact_read.add_argument("--representation", choices=["text", "base64"], default="text")
    artifact_export = content_artifact_sub.add_parser("export")
    artifact_export.add_argument("project_id")
    artifact_export.add_argument("reference_id")
    artifact_export.add_argument("destination")
    artifact_export.add_argument("--overwrite", action="store_true")
    artifact_replay = content_artifact_sub.add_parser("replay")
    artifact_replay.add_argument("project_id")
    artifact_replay.add_argument("reference_id")
    artifact_verify = content_artifact_sub.add_parser("verify")
    artifact_verify.add_argument("project_id")
    artifact_bundle_export = content_artifact_sub.add_parser("export-bundle")
    artifact_bundle_export.add_argument("project_id")
    artifact_bundle_export.add_argument("destination")
    artifact_bundle_export.add_argument("--overwrite", action="store_true")
    artifact_bundle_restore = content_artifact_sub.add_parser("restore-bundle")
    artifact_bundle_restore.add_argument("project_id")
    artifact_bundle_restore.add_argument("bundle")
    artifact_bundle_restore.add_argument("--actor-id", default="human:operator")

    workspace = commands.add_parser("workspace")
    workspace.add_argument("project_id")

    hierarchy = commands.add_parser("hierarchy")
    hierarchy.add_argument("project_id")
    hierarchy.add_argument("--version")
    hierarchy.add_argument("--history", action="store_true")

    hierarchy_correct = commands.add_parser("hierarchy-correct")
    hierarchy_correct.add_argument("project_id")
    hierarchy_correct.add_argument("operation", choices=["split", "merge"])
    hierarchy_correct.add_argument("--version")
    hierarchy_correct.add_argument("--unit", action="append", required=True, help="Target unit ID; repeat for merge")
    hierarchy_correct.add_argument("--offset", type=int, help="Split offset")
    hierarchy_correct.add_argument("--offset-basis", choices=["unit-relative", "manuscript"], default="unit-relative")
    hierarchy_correct.add_argument("--title", help="Optional merged unit title")
    hierarchy_correct.add_argument("--reason", default="Manual boundary correction")
    hierarchy_correct.add_argument("--expected-digest")

    objects = commands.add_parser("story-objects")
    objects.add_argument("project_id")
    objects.add_argument("--type")

    artifact_create = commands.add_parser("story-artifact-create")
    artifact_create.add_argument("project_id")
    artifact_create.add_argument("artifact_type", choices=ARTIFACT_TYPES)
    artifact_create.add_argument("stable_key")
    artifact_create.add_argument("--payload", required=True, help="Typed payload JSON string or path")
    artifact_create.add_argument("--decision-state", choices=DECISION_STATES, default="draft")
    artifact_create.add_argument("--source-unit", action="append")
    artifact_create.add_argument("--manuscript-version")
    artifact_create.add_argument("--hierarchy-digest")
    artifact_create.add_argument("--story-object", action="append")
    artifact_create.add_argument("--card-ref", action="append", help="JSON object with cardId and cardRevisionId")
    artifact_create.add_argument("--run-id", action="append")
    artifact_create.add_argument("--parent-artifact")
    artifact_create.add_argument("--alternative", action="append")
    artifact_create.add_argument("--alternative-group-key")
    artifact_create.add_argument("--provenance", help="Provenance JSON string or path")

    artifact_list = commands.add_parser("story-artifact-list")
    artifact_list.add_argument("project_id")
    artifact_list.add_argument("--type", choices=ARTIFACT_TYPES)
    artifact_list.add_argument("--decision-state", choices=DECISION_STATES)
    artifact_list.add_argument("--alternative-group-id")

    artifact_show = commands.add_parser("story-artifact-show")
    artifact_show.add_argument("project_id")
    artifact_show.add_argument("artifact_id")
    artifact_show.add_argument("--revision", type=int)
    artifact_show.add_argument("--history", action="store_true")

    artifact_revise = commands.add_parser("story-artifact-revise")
    artifact_revise.add_argument("project_id")
    artifact_revise.add_argument("artifact_id")
    artifact_revise.add_argument("expected_parent_revision_id")
    artifact_revise.add_argument("--payload", help="Replacement typed payload JSON string or path")
    artifact_revise.add_argument("--decision-state", choices=DECISION_STATES)
    artifact_revise.add_argument("--source-unit", action="append")
    artifact_revise.add_argument("--manuscript-version")
    artifact_revise.add_argument("--hierarchy-digest")
    artifact_revise.add_argument("--story-object", action="append")
    artifact_revise.add_argument("--card-ref", action="append", help="JSON object with cardId and cardRevisionId")
    artifact_revise.add_argument("--run-id", action="append")
    artifact_revise.add_argument("--parent-artifact")
    artifact_revise.add_argument("--alternative", action="append")
    artifact_revise.add_argument("--provenance", help="Provenance JSON string or path")

    artifact_recover = commands.add_parser("story-artifact-recover")
    artifact_recover.add_argument("project_id")
    artifact_recover.add_argument("--repair", action="store_true")
    artifact_rebuild = commands.add_parser("story-artifact-rebuild")
    artifact_rebuild.add_argument("project_id")

    answers = commands.add_parser("answers")
    answers.add_argument("project_id")

    run = commands.add_parser("run")
    run.add_argument("--request", help="JSON string or file containing full run request")
    run.add_argument("--project")
    run.add_argument("--writing")
    run.add_argument("--context")
    run.add_argument("--mode", default="evaluate")
    run.add_argument("--execution-path", choices=["deterministic", "verified-provider"])
    run.add_argument("--verify-provider", action="store_true", help="Run the selected provider canary in this CLI process before Card reasoning")
    run.add_argument("--cards", help="Comma-separated card IDs")
    run.add_argument("--unit-type", default="scene")
    run.add_argument("--stage", default="draft")
    run.add_argument("--intent", default="")
    run.add_argument("--symptom", action="append", default=[])
    run.add_argument("--satisfied-card", action="append", default=[], help="Already satisfied Card ID; repeat or use commas")
    run.add_argument("--activation-bundle", action="append", default=[], help="Activation bundle ID; repeat or use commas")

    route_preview = commands.add_parser("route-preview")
    route_preview.add_argument("--request", help="JSON string or file containing full route request")
    route_preview.add_argument("--project")
    route_preview.add_argument("--writing")
    route_preview.add_argument("--context")
    route_preview.add_argument("--execution-path", choices=["deterministic", "verified-provider"])
    route_preview.add_argument("--verify-provider", action="store_true", help="Run the selected provider canary in this CLI process before routing")
    route_preview.add_argument("--cards", help="Comma-separated Card IDs")
    route_preview.add_argument("--unit-type")
    route_preview.add_argument("--stage")
    route_preview.add_argument("--intent")
    route_preview.add_argument("--symptom", action="append", default=[])
    route_preview.add_argument("--protected-invariant", action="append", default=[])
    route_preview.add_argument("--satisfied-card", action="append", default=[], help="Already satisfied Card ID; repeat or use commas")
    route_preview.add_argument("--activation-bundle", action="append", default=[], help="Activation bundle ID; repeat or use commas")

    run_show = commands.add_parser("run-show")
    run_show.add_argument("run_id")

    decide = commands.add_parser("proposal-decide")
    decide.add_argument("proposal_id")
    decide.add_argument("decision", choices=["accept", "reject", "defer"])
    decide.add_argument("--rationale", default="")

    events = commands.add_parser("events")
    events.add_argument("--after", type=int, default=0)
    events.add_argument("--limit", type=int, default=200)

    server = commands.add_parser("serve")
    server.add_argument("--host", default=os.environ.get("HAPA_WISDOM_STUDIO_HOST", "127.0.0.1"))
    server.add_argument("--port", type=int, default=int(os.environ.get("HAPA_WISDOM_STUDIO_PORT", "8800")))

    register = commands.add_parser("register")
    register.add_argument("--dry-run", action="store_true")

    smoke = commands.add_parser("smoke")
    smoke.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    add_ai_job_parser(commands)
    add_mode_parser(commands)
    add_rewrite_variant_parser(commands)
    add_tool_authority_parser(commands)
    add_heuristic_semantic_migration_parser(commands)
    return root


def register_node(dry_run: bool = False) -> dict[str, Any]:
    registry_path = Path.home() / ".hapa_node_registry.json"
    registry = {"version": "1.0", "updated_at": utc_now(), "nodes": {}}
    if registry_path.exists():
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    nodes = registry.setdefault("nodes", {})
    if not isinstance(nodes, dict):
        raise ValueError("canonical Hapa node registry uses an unsupported nodes shape")
    repo = Path(__file__).resolve().parent.parent
    entry = {
        "node_type": "writer-studio-node",
        "display_name": "Hapa Wisdom Studio",
        "description": "Card-guided Writer's Studio with deterministic evidence tools, bounded Avatar execution, and a restart-safe local desktop lifecycle.",
        "launch_config": {
            "command": "hapa-wisdom-desktop start",
            "status_command": "hapa-wisdom-desktop --json status",
            "manager": "macOS-user-LaunchAgent",
            "credential_args": False,
            "packaged_web": True,
        },
        "developer_launch_config": {
            "command": "python3 -m hapa_wisdom_studio serve",
            "cwd": str(repo),
            "env": {"HAPA_WISDOM_STUDIO_PORT": "8800"},
        },
        "default_port": 8800,
        "auth_type": "bearer",
        "capabilities": CAPABILITIES["features"],
        "auto_start": False,
        "requirements": {"python": ">=3.9", "platform": "macOS user session"},
        "service_lifecycle": {
            "label": "ai.hapa.wisdom-studio",
            "controls": ["start", "stop", "restart", "status", "reload", "repair"],
            "storyboard_timeout_seconds": 300,
            "health_gate": "/health nodeId=hapa-wisdom-studio",
            "data_preservation": "append-only data is outside immutable releases",
            "credential_publication": "never process arguments, renderer, status, or logs",
        },
        "manifest": str(repo / "hapa-node.json"),
        "health_url": "http://127.0.0.1:8800/health",
        "ui_url": "http://127.0.0.1:8800/",
    }
    nodes["wisdom-studio-node"] = entry
    registry["updated_at"] = utc_now()
    if not dry_run:
        temp = registry_path.with_suffix(".tmp")
        temp.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(registry_path)
    return {"ok": True, "dryRun": dry_run, "registry": str(registry_path), "key": "wisdom-studio-node", "entry": entry}


def smoke(db_path: str, catalog_path: str) -> dict[str, Any]:
    started_at = utc_now()
    started = time.perf_counter()
    steps: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []
    context: dict[str, Any] = {}
    catalog = Path(catalog_path).expanduser()
    catalog_digest = (
        hashlib.sha256(catalog.read_bytes()).hexdigest()
        if catalog.is_file() and not catalog.is_symlink()
        else "unavailable"
    )
    run_material = json.dumps(
        {
            "contract": "hapa.wisdom-smoke-receipt.v1",
            "nodeId": "hapa-wisdom-studio",
            "nodeVersion": __version__,
            "databaseSchemaVersion": SCHEMA_VERSION,
            "catalogDigest": catalog_digest,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    run_id = f"smoke-{hashlib.sha256(run_material.encode('utf-8')).hexdigest()[:16]}"

    def step(name: str, operation: Any) -> bool:
        step_started = time.perf_counter()
        try:
            ok, data = operation()
            error = None if ok else {
                "code": "smoke_assertion_failed",
                "message": f"{name} did not satisfy its deterministic assertion",
            }
        except Exception as raised:  # Convert the exact failing step to CLI JSON.
            ok = False
            data = {}
            error = {
                "code": type(raised).__name__,
                "message": f"{name} failed with {type(raised).__name__}",
            }
        duration = round(time.perf_counter() - step_started, 6)
        result = {
            "name": name,
            "ok": bool(ok),
            "duration_seconds": duration,
            "error": error,
            "data": data if isinstance(data, dict) else {"value": data},
        }
        steps.append(result)
        if error:
            errors.append({"step": name, **error})
        return bool(ok)

    def import_catalog(cards: CardCatalog) -> tuple[bool, dict[str, Any]]:
        imported = cards.import_csv(catalog_path, "smoke")
        context["catalogImport"] = imported
        actual = len(cards.list(limit=1000))
        return actual == 160, {"actual": actual}

    def validate_catalog(cards: CardCatalog) -> tuple[bool, dict[str, Any]]:
        validation = cards.validate()
        return bool(validation.get("ok")), {
            key: value for key, value in validation.items() if key != "ok"
        }

    with Database(db_path) as db:
        cards = CardCatalog(db)
        studio = StoryStudio(db)
        engine = WisdomEngine(db)
        if step("catalog has 160 cards", lambda: import_catalog(cards)) and step(
            "catalog validates", lambda: validate_catalog(cards)
        ):
            project = studio.create_project(
                "Smoke Novel",
                constitution={"premise": "A pilot must choose between truth and belonging."},
                actor_id="smoke",
            )
            context["project"] = project
            text = """# Chapter One

Mara crossed the silent harbor before dawn. She promised Ivo she would return.

***

Ivo found the broken compass and understood that Mara had lied.

# Chapter Two

Mara returned at night, but the city gates had closed. Therefore she climbed the old wall."""

            def ingest_source() -> tuple[bool, dict[str, Any]]:
                ingest = studio.ingest_text(
                    project["id"], text, "smoke.md", actor_id="smoke"
                )
                context["ingest"] = ingest
                return ingest["chunkCount"] >= 2, {"actual": ingest["chunkCount"]}

            if step("manuscript chunked", ingest_source):
                def distill_source() -> tuple[bool, dict[str, Any]]:
                    distilled = studio.distill(project["id"], actor_id="smoke")
                    context["distilled"] = distilled
                    actual = distilled["created"].get("wisdomAnswers")
                    return actual == 160, {"actual": actual}

                if step("wisdom answers created", distill_source):
                    def run_cards() -> tuple[bool, dict[str, Any]]:
                        run = engine.run(
                            {
                                "projectId": project["id"],
                                "mode": "evaluate",
                                "observedSymptoms": ["The causal turn feels abrupt"],
                                "intentStatement": "Create curiosity while preserving Mara's ambiguity.",
                                "protectedInvariants": ["Mara's ambiguity"],
                                "cardIds": ["NAR-002", "NAR-009", "REV-023"],
                            },
                            actor_id="smoke",
                        )
                        context["run"] = run
                        actual = len(run["cardRuns"])
                        return 1 <= actual <= 3, {"actual": actual}

                    if step("card run selects 1-3 cards", run_cards):
                        run = context["run"]
                        step(
                            "deterministic run does not claim Avatar participation",
                            lambda: (
                                run["execution"]["participants"] == []
                                and run["execution"]["avatarParticipation"] == "not-invoked",
                                {
                                    "participantCount": len(run["execution"]["participants"]),
                                    "avatarParticipation": run["execution"]["avatarParticipation"],
                                },
                            ),
                        )
                        step(
                            "revision transaction created",
                            lambda: (
                                run["revisionTransaction"]["status"] == "proposed",
                                {"status": run["revisionTransaction"]["status"]},
                            ),
                        )
                        step(
                            "append-only events recorded",
                            lambda: (
                                db.counts()["events"] > 0,
                                {"actual": db.counts()["events"]},
                            ),
                        )

    completed_at = utc_now()
    run = context.get("run") or {}
    project = context.get("project") or {}
    ingest = context.get("ingest") or {}
    transaction = run.get("revisionTransaction") or {}
    receipt = {
        "schemaVersion": "hapa.wisdom-smoke-receipt.v1",
        "ok": bool(steps) and all(item["ok"] for item in steps) and len(steps) == 8,
        "run_id": run_id,
        "started_at": started_at,
        "completed_at": completed_at,
        "duration_seconds": round(time.perf_counter() - started, 6),
        "steps_results": steps,
        "tasks": [
            {"kind": "project", "id": project["id"], "status": "completed"},
            {"kind": "analysis-run", "id": run["runId"], "status": "completed"},
        ] if run else [],
        "artifacts": [
            {"kind": "manuscript-version", "id": ingest["manuscriptVersionId"]},
            {
                "kind": "revision-transaction",
                "id": transaction["transactionId"],
                "status": "proposed",
            },
        ] if run else [],
        "errors": errors,
        "provenance": {
            "nodeId": "hapa-wisdom-studio",
            "nodeVersion": __version__,
            "databaseSchemaVersion": SCHEMA_VERSION,
            "catalogDigest": catalog_digest,
            "sourceClass": "synthetic-public-fixture",
            "providerParticipation": "none",
            "avatarParticipation": "not-invoked",
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "externalWritePerformed": False,
        },
        "checks": [
            {"name": item["name"], "ok": item["ok"], **item["data"]}
            for item in steps
        ],
        "catalogImport": context.get("catalogImport"),
    }
    return receipt


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "serve":
        serve(args.host, args.port, args.db)
        return 0
    if args.command == "register":
        emit(register_node(args.dry_run))
        return 0
    if args.command == "smoke":
        result = smoke(args.db, args.catalog)
        emit(result)
        return 0 if result["ok"] else 1
    if args.command == "providers":
        registry = ProviderRegistry()
        if args.provider_command == "list":
            result = registry.document()
        elif args.provider_command == "show":
            result = registry.get(args.provider_id)
        elif args.provider_command == "probe":
            result = registry.probe(args.provider_id, depth=args.depth, model_id=args.model)
        elif args.provider_command == "qualify":
            rgb_qualification = None
            if args.rgb_qualification:
                with Database(args.db) as qualification_db:
                    rgb_qualification = MemoryStore(qualification_db).role_qualification(
                        args.rgb_qualification
                    )
            result = qualify_local_provider(
                registry,
                args.provider_id,
                args.model_id,
                rgb_qualification=rgb_qualification,
            )
        elif args.provider_command == "select":
            result = registry.set_selection(args.provider_id, args.model_id)
        elif args.provider_command == "invoke":
            result = registry.invoke(args.provider_id, load_json_arg(args.request, {}), model_id=args.model_id)
        else:
            raise ValueError(f"unknown provider command: {args.provider_command}")
        emit(result)
        return 0
    if args.command == "project-bundle":
        operation = args.project_bundle_command
        if operation == "create":
            result = ProjectBundle(args.db, args.artifact_root).create(
                args.project_id,
                args.destination,
                scope=args.scope,
                overwrite=args.overwrite,
            )
        elif operation == "verify":
            result = ProjectBundle.verify(args.archive)
        elif operation == "restore":
            result = ProjectBundle.restore(args.archive, args.target_database, args.target_artifact_root)
        else:
            work_root = Path(args.work_root).expanduser().resolve()
            if work_root.exists():
                raise ProjectBundleError("project_bundle_drill_destination_exists", "drill work root must not already exist", 409)
            archive = work_root / "project.private.hapa.zip"
            restored_database = work_root / "restored" / "studio.sqlite3"
            restored_artifacts = work_root / "restored" / "artifacts"
            created = ProjectBundle(args.db, args.artifact_root).create(args.project_id, archive)
            verified = ProjectBundle.verify(archive)
            restored = ProjectBundle.restore(archive, restored_database, restored_artifacts)
            result = {
                "ok": created["verified"] and verified["verified"] and restored["verified"],
                "schemaVersion": "hapa.wisdom-studio.project-bundle-drill.v1",
                "workRoot": str(work_root),
                "created": created,
                "verified": verified,
                "restored": restored,
                "custodyEquivalent": created["manifest"]["custody"] == restored["custody"],
                "qualityMeasured": False,
            }
        emit(result)
        return 0 if result.get("ok") else 2
    if args.command == "workspace-backup":
        operation = args.workspace_backup_command
        if operation == "create":
            result = WorkspaceBackup(args.db, args.artifact_root).create(args.destination, overwrite=args.overwrite)
        elif operation == "verify":
            result = WorkspaceBackup.verify(args.archive)
        elif operation == "restore":
            result = WorkspaceBackup.restore(args.archive, args.target_database, args.target_artifact_root)
            if args.rebuild_projections:
                result["projectionRebuild"] = WorkspaceBackup.rebuild_projections(args.target_database)
                result["ok"] = result["ok"] and result["projectionRebuild"]["ok"]
        elif operation == "rebuild-projections":
            result = WorkspaceBackup.rebuild_projections(args.database)
        else:
            work_root = Path(args.work_root).expanduser().resolve()
            archive = work_root / "workspace.hapa-backup.zip"
            restored_database = work_root / "restored" / "studio.sqlite3"
            restored_artifacts = work_root / "restored" / "artifacts"
            if work_root.exists():
                raise WorkspaceBackupError("workspace_backup_drill_destination_exists", "drill work root must not already exist")
            created = WorkspaceBackup(args.db, args.artifact_root).create(archive)
            verified = WorkspaceBackup.verify(archive)
            restored = WorkspaceBackup.restore(archive, restored_database, restored_artifacts)
            rebuilt = WorkspaceBackup.rebuild_projections(restored_database)
            result = {
                "ok": created["verified"] and verified["verified"] and restored["verified"] and rebuilt["ok"],
                "schemaVersion": "hapa.wisdom-studio.workspace-backup-drill.v1",
                "workRoot": str(work_root),
                "created": created,
                "verified": verified,
                "restored": restored,
                "projectionRebuild": rebuilt,
                "custodyEquivalent": created["custody"] == restored["custody"],
                "qualityMeasured": False,
            }
        emit(result)
        return 0 if result.get("ok") else 2
    if args.command == "card-quality":
        result = evaluate_card_reasoning_quality(
            load_json_arg(args.suite, default_card_reasoning_quality_suite()),
            load_json_arg(args.thresholds),
        )
        emit(result)
        return 0 if result.get("gate", {}).get("passed") is True else 2
    if args.command == "semantic-quality":
        try:
            if args.semantic_quality_command == "evaluate":
                result = evaluate_semantic_quality(
                    load_json_arg(args.suite),
                    load_json_arg(args.thresholds),
                )
                exit_code = 0 if result.get("passed") is True else 2
            elif args.semantic_quality_command == "reference":
                result = semantic_quality_reference_report()
                exit_code = 0 if result.get("passed") is True else 2
            elif args.semantic_quality_command == "replay":
                result = replay_semantic_quality_reference(load_json_arg(args.report))
                exit_code = 0 if result.get("valid") is True else 2
            else:
                raise SemanticQualityError(
                    "unknown semantic quality command",
                    "semantic_quality_request_invalid",
                )
        except SemanticQualityError as error:
            emit({"ok": False, "code": error.code, "error": str(error)})
            return 2
        except (OSError, TypeError, ValueError) as error:
            emit(
                {
                    "ok": False,
                    "code": "semantic_quality_request_invalid",
                    "error": str(error),
                }
            )
            return 2
        emit(result)
        return exit_code
    if args.command == "source-registry":
        try:
            source_registry = SourceRegistry()
            if args.source_registry_command == "document":
                result = source_registry.document()
            elif args.source_registry_command == "entry":
                result = source_registry.entry(args.source_id)
            elif args.source_registry_command == "citation":
                result = source_registry.citation(args.locator_id)
            elif args.source_registry_command in {"replay", "audit"}:
                result = source_registry.assert_replay()
            else:
                raise SourceRegistryError(
                    "Unknown source registry command",
                    code="source_registry_request_invalid",
                    details={"command": args.source_registry_command},
                )
        except SourceRegistryError as error:
            emit({"ok": False, **error.to_dict()})
            return 2
        emit(result)
        return 0
    if args.command == "tag-registry":
        try:
            tag_registry = TagRegistry()
            if args.tag_registry_command == "document":
                result = tag_registry.document()
            elif args.tag_registry_command == "tag":
                result = tag_registry.get(args.tag_id)
            elif args.tag_registry_command == "category":
                result = tag_registry.category(args.category_id)
            elif args.tag_registry_command == "family":
                result = tag_registry.family(args.family_id)
            elif args.tag_registry_command == "alias":
                result = tag_registry.alias(args.alias_id)
            elif args.tag_registry_command == "locator":
                result = tag_registry.locator(args.locator_id)
            elif args.tag_registry_command == "resolve":
                result = tag_registry.resolve(args.value)
            elif args.tag_registry_command == "search":
                result = tag_registry.search(
                    args.query,
                    category_id=args.category,
                    family_id=args.family,
                    limit=args.limit,
                    offset=args.offset,
                )
            elif args.tag_registry_command == "card":
                result = tag_registry.card_projection(args.card_id)
            elif args.tag_registry_command in {"replay", "audit"}:
                result = tag_registry.assert_replay()
            else:
                raise TagRegistryError(
                    "Unknown tag registry command",
                    code="tag_registry_request_invalid",
                    details={"command": args.tag_registry_command},
                )
        except TagRegistryError as error:
            emit({"ok": False, **error.to_dict()})
            return 2
        emit(result)
        return 0
    if args.command == "learning-taxonomy":
        try:
            taxonomy = SubdeckTaxonomy()
            if args.learning_taxonomy_command == "document":
                result = taxonomy.document()
            elif args.learning_taxonomy_command == "track":
                result = taxonomy.track(args.track_id)
            elif args.learning_taxonomy_command == "family":
                result = taxonomy.family(args.family_id)
            elif args.learning_taxonomy_command == "facet":
                result = taxonomy.facet(args.facet_id)
            elif args.learning_taxonomy_command == "subdeck":
                result = taxonomy.assignment(args.exact_subdeck_label)
            elif args.learning_taxonomy_command == "card":
                result = taxonomy.card_mapping(args.card_id)
            elif args.learning_taxonomy_command == "replay":
                result = taxonomy.assert_replay()
            else:
                raise SubdeckTaxonomyError(
                    "Unknown learning-taxonomy command",
                    code="subdeck_taxonomy_request_invalid",
                    details={"command": args.learning_taxonomy_command},
                )
        except SubdeckTaxonomyError as error:
            emit({"ok": False, **error.to_dict()})
            return 2
        emit(result)
        return 0
    agent_registry = AgentRegistryClient()
    if args.command == "agent-registry":
        if args.agent_registry_command == "status":
            result = agent_registry.document()
        elif args.agent_registry_command == "list":
            result = agent_registry.list()
        else:
            result = agent_registry.resolve(
                args.agent_id,
                args.role,
                split_cli_values(args.capability),
            )
        emit(result)
        return 0
    provider_registry = ProviderRegistry()
    with Database(args.db) as db:
        cards = CardCatalog(db)
        studio = StoryStudio(db)
        engine = WisdomEngine(
            db,
            provider_registry=provider_registry,
            agent_registry=agent_registry,
        )
        avatar_executor = HermesAvatarExecutor(db)
        command = args.command
        if command == "ai-job":
            result = execute_ai_job_command(args, db, provider_registry)
        elif command == "mode":
            result = execute_mode_command(
                args,
                db,
                provider_registry,
                engine=engine,
            )
        elif command == "rewrite-variant":
            result = execute_rewrite_variant_command(
                args,
                db,
                provider_registry,
            )
        elif command == "tool-authority":
            result = execute_tool_authority_command(args, db)
        elif command == "semantic-migration":
            handled, result = execute_heuristic_semantic_migration_command(db, args)
            if not handled or result is None:
                raise HeuristicSemanticMigrationError(
                    "heuristic_semantic_migration_route_unknown",
                    "unknown semantic migration command",
                    status=400,
                )
        elif command in {"health", "status"}:
            result = {"ok": True, "nodeId": "hapa-wisdom-studio", "version": __version__, "database": str(db.path), "counts": db.counts(), "readiness": readiness_document(provider_registry, agent_registry, avatar_executor.status(probe=False)), "runtimeSettings": runtime_settings_document(provider_registry)}
        elif command == "readiness":
            result = readiness_document(provider_registry, agent_registry, avatar_executor.status(probe=False))
        elif command == "provider-contract":
            result = provider_contract_document()
        elif command == "capabilities":
            result = capabilities_document(provider_registry, agent_registry, avatar_executor.status(probe=False))
        elif command == "agent-telemetry":
            try:
                result = project_agent_telemetry(
                    db,
                    args.project_id,
                    readiness_document(provider_registry),
                )
            except AgentTelemetryError as error:
                emit(error.document())
                return 2
        elif command == "memory":
            store = MemoryStore(db)
            operations = MemoryOperations(db)
            subcommand = args.memory_command
            if subcommand == "import-codex":
                result = store.import_codex_rollout(
                    args.source,
                    title=args.title,
                    realm=args.realm,
                    authority_scope=args.authority_scope,
                )
            elif subcommand == "inventory-codex":
                result = inventory_codex_rollouts(
                    args.source_root,
                    minimum_messages=args.minimum_messages,
                    maximum_messages=args.maximum_messages,
                    limit=args.limit,
                )
            elif subcommand == "coverage":
                result = store.coverage(args.import_id)
            elif subcommand == "list":
                result = store.occurrences(
                    args.native_conversation_id,
                    offset=args.offset,
                    limit=args.limit,
                )
            elif subcommand == "show":
                result = store.occurrence(args.occurrence_id)
            elif subcommand == "representations":
                result = store.representations(args.occurrence_id)
            elif subcommand == "query":
                result = store.query(args.query, limit=args.limit)
            elif subcommand in {
                "capsule", "reconcile", "artifact", "packet", "rgb-qualify", "state-compile",
                "compact", "compact-invalidate", "compact-expand", "compact-evaluate", "inheritance-packet",
                "recollection", "inspector-entry",
            }:
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise MemoryIntegrityError(
                        "memory_contract_invalid",
                        "memory request must resolve to one JSON object",
                        status=400,
                    )
                if subcommand == "capsule":
                    result = store.create_capsule(request)
                elif subcommand == "reconcile":
                    result = store.reconcile_assertions(request)
                elif subcommand == "artifact":
                    result = store.append_artifact(request)
                elif subcommand == "rgb-qualify":
                    result = store.qualify_rgb(request, provider_registry)
                elif subcommand == "state-compile":
                    result = store.compile_structured_state(request)
                elif subcommand == "compact":
                    result = store.compile_compaction_node(request)
                elif subcommand == "compact-invalidate":
                    result = store.invalidate_compaction(request)
                elif subcommand == "compact-expand":
                    result = store.expand_compaction(request)
                elif subcommand == "compact-evaluate":
                    result = store.evaluate_compaction_retrieval(request)
                elif subcommand == "inheritance-packet":
                    result = store.compile_inheritance_packet(request, provider_registry)
                elif subcommand == "recollection":
                    result = store.generate_recollection(request, provider_registry)
                elif subcommand == "inspector-entry":
                    result = store.append_inspector_annotation(request, actor_id=args.actor_id)
                else:
                    result = store.compile_orientation_packet(request)
            elif subcommand == "artifact-show":
                result = store.artifact(args.artifact_id)
            elif subcommand == "reconciliation-show":
                result = store.assertion_reconciliation(args.reconciliation_id)
            elif subcommand == "rgb-qualification-show":
                result = store.role_qualification(args.qualification_id)
            elif subcommand == "state-show":
                result = store.structured_state(args.state_id)
            elif subcommand == "compact-show":
                result = store.compaction_node(args.node_id)
            elif subcommand == "inheritance-packet-show":
                result = store.inheritance_packet(args.packet_id)
            elif subcommand == "recollection-show":
                result = store.generated_recollection(args.generation_id)
            elif subcommand == "inspector":
                result = operations.inspector_overview(args.project_id)
            elif subcommand == "inheritance-lab":
                result = operations.inheritance_lab_overview(args.packet_id)
            elif subcommand == "wisdom-specialists":
                result = WisdomSpecialistWorkbench(db).overview(
                    args.project_id, args.card_ids
                )
            elif subcommand == "m6-status":
                result = m6_status_document()
            elif subcommand == "inspector-entries":
                result = store.inspector_annotations(
                    target_type=args.target_type,
                    target_id=args.target_id,
                    limit=args.limit,
                )
            elif subcommand == "inspector-entry-show":
                result = store.inspector_annotation(args.annotation_id)
            elif subcommand == "bridge-map":
                result = ownership_map()
            elif subcommand in {"bridge-enqueue", "bridge-ack", "bridge-revoke"}:
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise MemoryBridgeError(
                        "memory_bridge_contract_invalid",
                        "memory bridge request must resolve to one JSON object",
                        status=400,
                    )
                bridge = MemoryBridgeStore(db)
                if subcommand == "bridge-enqueue":
                    result = bridge.enqueue(request)
                elif subcommand == "bridge-ack":
                    result = bridge.acknowledge(request)
                else:
                    result = bridge.revoke(request)
            elif subcommand == "bridge-show":
                result = MemoryBridgeStore(db).projection(args.outbox_id)
            elif subcommand == "bridge-cursor":
                result = MemoryBridgeStore(db).cursor(args.bridge_id)
            elif subcommand == "bridge-replay":
                result = MemoryBridgeStore(db).replay()
            elif subcommand == "doctor":
                result = operations.doctor()
            elif subcommand == "audit":
                result = operations.audit()
            elif subcommand == "export":
                result = operations.export_manifest()
            elif subcommand == "export-verify":
                manifest = load_json_arg(args.manifest)
                if not isinstance(manifest, dict):
                    raise MemoryIntegrityError(
                        "memory_export_invalid",
                        "portable manifest must resolve to one JSON object",
                        status=400,
                    )
                result = operations.verify_export(manifest)
            elif subcommand == "rebuild-verify":
                result = operations.rebuild_verification()
            elif subcommand == "rollback-verify":
                result = operations.rollback_verification()
            elif subcommand == "benchmark":
                reports = [
                    run_profile(
                        profile,
                        work_root=(Path(args.work_root) / profile) if args.work_root else None,
                    )
                    for profile in args.profiles
                ]
                result = build_suite_report(reports)
            else:
                result = store.replay()
        elif command == "experience":
            try:
                store = ExperienceStore(db)
                assert_experience_scope(db, args.project_id, args.card_id)
                subcommand = args.experience_command
                if subcommand == "tail":
                    result = store.tail(args.project_id, args.card_id)
                elif subcommand == "list":
                    result = store.list(
                        args.project_id,
                        args.card_id,
                        after_sequence=args.after_sequence,
                        include_legacy=not args.exclude_legacy,
                    )
                elif subcommand == "get":
                    result = scoped_experience_event(
                        store,
                        args.project_id,
                        args.card_id,
                        args.event_id,
                    )
                elif subcommand == "projection":
                    result = store.projection(args.project_id, args.card_id)
                elif subcommand == "health":
                    result = store.health(args.project_id, args.card_id)
                elif subcommand == "checkpoint":
                    result = store.checkpoint(
                        args.project_id,
                        args.card_id,
                        actor_id=EXPERIENCE_HUMAN_ACTOR,
                    )
                elif subcommand in {"replay", "recover"}:
                    cursor = load_json_arg(args.cursor) if args.cursor else None
                    if cursor is not None and not isinstance(cursor, dict):
                        raise ExperienceIntegrityError(
                            "experience_input_invalid",
                            "Experience cursor must be an object or null",
                            status=400,
                        )
                    result = (
                        store.replay(args.project_id, args.card_id, cursor=cursor)
                        if subcommand == "replay"
                        else store.recover(args.project_id, args.card_id, cursor=cursor)
                    )
                else:
                    request = load_json_arg(args.request)
                    target_event_id = getattr(args, "event_id", None)
                    if target_event_id is not None:
                        scoped_experience_event(
                            store,
                            args.project_id,
                            args.card_id,
                            target_event_id,
                        )
                    request = validate_human_experience_request(
                        request,
                        args.project_id,
                        args.card_id,
                        operation=subcommand,
                        target_event_id=target_event_id,
                    )
                    result = store.append(request)
            except ExperienceIntegrityError as error:
                emit(error.document())
                return 2
        elif command == "evidence-anchor":
            try:
                store = EvidenceAnchorRebaseStore(db)
                subcommand = args.evidence_anchor_command
                if subcommand == "create":
                    result = create_anchor_from_request(
                        store,
                        args.project_id,
                        load_evidence_json_arg(args.request),
                    )
                elif subcommand == "get":
                    result = scoped_anchor(store, args.project_id, args.anchor_id)
                elif subcommand == "current":
                    scoped_anchor(store, args.project_id, args.anchor_id)
                    result = quote_redacted_public_document(
                        store.current_projection(args.project_id, args.anchor_id)
                    )
                elif subcommand == "replay":
                    scoped_anchor(store, args.project_id, args.anchor_id)
                    result = store.replay_anchor(args.project_id, args.anchor_id)
                elif subcommand == "rebase-propose":
                    result = propose_rebase_from_request(
                        store,
                        args.project_id,
                        args.anchor_id,
                        load_evidence_json_arg(args.request),
                    )
                elif subcommand == "rebase-get":
                    result = quote_redacted_public_document(scoped_rebase(
                        store,
                        args.project_id,
                        args.anchor_id,
                        args.rebase_id,
                    ))
                elif subcommand == "rebase-replay":
                    scoped_rebase(
                        store,
                        args.project_id,
                        args.anchor_id,
                        args.rebase_id,
                    )
                    result = store.replay_rebase(args.project_id, args.rebase_id)
                elif subcommand == "review-append":
                    result = review_rebase_from_request(
                        store,
                        args.project_id,
                        args.anchor_id,
                        args.rebase_id,
                        load_evidence_json_arg(args.request),
                    )
                elif subcommand == "review-get":
                    result = quote_redacted_public_document(scoped_review(
                        store,
                        args.project_id,
                        args.anchor_id,
                        args.rebase_id,
                        args.review_id,
                    ))
                elif subcommand == "review-replay":
                    scoped_review(
                        store,
                        args.project_id,
                        args.anchor_id,
                        args.rebase_id,
                        args.review_id,
                    )
                    result = store.replay_review(args.project_id, args.review_id)
                else:
                    assert_evidence_project(db, args.project_id)
                    result = store.recover(args.project_id)
            except EvidenceAnchorError as error:
                emit(error.document())
                return 2
        elif command == "causality":
            try:
                store = CausalityGraphStore(db)
                subcommand = args.causality_command
                if subcommand == "append":
                    result = append_causality_graph_from_request(
                        store,
                        args.project_id,
                        load_causality_json_arg(args.request),
                    )
                elif subcommand == "list":
                    result = store.list(args.project_id)
                elif subcommand == "get":
                    result = scoped_causality_graph(
                        store,
                        args.project_id,
                        args.graph_id,
                    )
                elif subcommand == "replay":
                    result = scoped_causality_replay(
                        store,
                        args.project_id,
                        args.graph_id,
                    )
                else:
                    result = store.recover(args.project_id, args.graph_id)
            except CausalityGraphError as error:
                emit(error.document())
                return 2
        elif command == "blind-evaluation":
            try:
                store = BlindEvaluationStore(db)
                subcommand = args.blind_evaluation_command
                if subcommand == "profile-create":
                    result = create_reader_profile_from_request(
                        store,
                        args.project_id,
                        load_blind_json_arg(args.request),
                    )
                elif subcommand == "profile-list":
                    result = list_reader_profiles(store, args.project_id)
                elif subcommand == "profile-show":
                    result = scoped_reader_profile(
                        store,
                        args.project_id,
                        args.profile_id,
                    )
                elif subcommand == "profile-revise":
                    result = revise_reader_profile_from_request(
                        store,
                        args.project_id,
                        args.profile_id,
                        load_blind_json_arg(args.request),
                    )
                elif subcommand == "session-create":
                    result = create_blind_session_from_request(
                        store,
                        args.project_id,
                        load_blind_json_arg(args.request),
                    )
                elif subcommand == "session-list":
                    result = list_blind_sessions(store, args.project_id)
                elif subcommand == "session-show":
                    result = scoped_blind_session(
                        store,
                        args.project_id,
                        args.session_id,
                    )
                elif subcommand == "packet":
                    result = scoped_blind_packet(
                        store,
                        args.project_id,
                        args.session_id,
                    )
                elif subcommand == "result-submit":
                    result = submit_blind_result_from_request(
                        store,
                        args.session_id,
                        load_blind_json_arg(args.request),
                        project_id=args.project_id,
                    )
                elif subcommand == "seal":
                    result = seal_blind_session_from_request(
                        store,
                        args.session_id,
                        load_blind_json_arg(args.request),
                        project_id=args.project_id,
                    )
                elif subcommand == "replay":
                    result = scoped_blind_replay(
                        store,
                        args.project_id,
                        args.session_id,
                    )
                else:
                    raise BlindEvaluationError(
                        "blind_evaluation_route_unknown",
                        "blind evaluation command does not exist",
                        status=404,
                    )
            except BlindEvaluationError as error:
                emit(error.document())
                return 2
        elif command == "avatar-executor":
            subcommand = args.avatar_executor_command
            if subcommand == "status":
                result = avatar_executor.status(probe=args.probe)
            elif subcommand == "bindings":
                result = {"items": avatar_executor.list_bindings()}
            elif subcommand == "bind":
                resolution = agent_registry.resolve(
                    args.agent_id,
                    args.role,
                    [args.capability],
                )
                if not resolution.get("resolved"):
                    reason = resolution.get("reason") or {}
                    raise AvatarExecutorError(
                        reason.get("code", "registry_identity_unresolved"),
                        reason.get("message", "The Registry identity is not eligible for executor binding."),
                    )
                result = avatar_executor.create_binding(
                    resolution,
                    profile_id=args.profile,
                    endpoint=args.endpoint,
                    expected_model_id=args.model,
                    capability_id=args.capability,
                    provider_version=args.provider_version,
                    model_version=args.model_version,
                    registry_event_sequence=args.registry_sequence,
                    allowed_toolsets=args.allow_toolset,
                    profile_attestation=load_json_arg(args.profile_attestation),
                )
            elif subcommand == "disable":
                result = avatar_executor.disable_binding(args.agent_id, args.role)
            elif subcommand == "start":
                result = avatar_executor.start(
                    load_json_arg(args.request, {}),
                    timeout_seconds=args.timeout,
                    fallback_policy=args.fallback_policy,
                )
            elif subcommand == "show":
                result = avatar_executor.get_job(args.job_id, include_events=args.history)
            elif subcommand == "events":
                result = {"items": avatar_executor.events(args.job_id, after=args.after)}
            elif subcommand == "sync-events":
                avatar_executor.ingest_events(args.job_id, timeout=args.timeout)
                result = avatar_executor.get_job(args.job_id, include_events=True)
            elif subcommand == "refresh":
                result = avatar_executor.refresh(args.job_id)
            elif subcommand == "approve":
                result = avatar_executor.approve(args.job_id, args.choice)
            elif subcommand == "cancel":
                result = avatar_executor.cancel(args.job_id)
            else:
                result = avatar_executor.replay(args.job_id)
        elif command == "avatar-council":
            try:
                result = execute_avatar_council_command(db, args)
            except AvatarCouncilError as error:
                emit(error.document())
                return 2
        elif command == "import-cards":
            result = cards.import_csv(args.path)
        elif command == "cards":
            result = {"items": cards.list(args.deck, args.query, args.limit)}
        elif command == "card":
            result = cards.get(args.card_id)
            if not result:
                raise KeyError(args.card_id)
        elif command == "validate-cards":
            result = cards.validate()
        elif command == "verify-card-source":
            result = verify_catalog_source(args.path)
        elif command == "wisdom-candidates":
            candidates = WisdomCandidateStore(db)
            if args.wisdom_candidate_command == "propose":
                result = candidates.propose(load_json_arg(args.request))
            elif args.wisdom_candidate_command == "get":
                result = candidates.get(args.candidate_id)
                if result is None:
                    raise KeyError(args.candidate_id)
            elif args.wisdom_candidate_command == "list":
                result = {"items": candidates.list(source_card_id=args.card_id, limit=args.limit)}
            elif args.wisdom_candidate_command == "decide":
                result = candidates.decide(load_json_arg(args.request))
            else:
                result = candidates.replay(args.candidate_id)
        elif command == "activation-bundles":
            bundles = ActivationBundleRegistry()
            if args.retrieve is not None:
                result = bundles.retrieve(args.retrieve.split(","), role=args.role)
            elif args.query is not None or args.status is not None:
                result = bundles.query(args.query, status=args.status)
            else:
                result = bundles.document()
        elif command == "card-relationships":
            result = cards.relationships(args.relation, args.source_card, args.target_card)
        elif command == "card-dependency-gate":
            result = cards.dependency_gate(
                [item.strip() for item in args.card_ids.split(",") if item.strip()],
                [item.strip() for item in args.satisfied.split(",") if item.strip()],
            )
        elif command == "project":
            if args.project_command == "list":
                result = {"items": studio.list_projects()}
            elif args.project_command == "create":
                result = studio.create_project(args.name, args.kind, load_json_arg(args.constitution, {}))
            else:
                result = studio.get_project(args.project_id)
                if not result:
                    raise KeyError(args.project_id)
        elif command == "ingest":
            result = studio.ingest_file(args.project_id, args.path)
        elif command == "distill":
            result = studio.distill(args.project_id, args.version)
        elif command == "semantic-distill-plan":
            result = SemanticDistillationService(db, provider_registry).plan(
                args.project_id,
                args.version,
                unit_type=args.unit_type,
            )
        elif command == "semantic-distill-run":
            if args.verify_provider:
                selection = provider_registry.selection()
                if not selection:
                    raise ValueError("select a provider and model before using --verify-provider")
                provider_registry.probe(
                    selection["providerId"],
                    depth="canary",
                    model_id=selection["modelId"],
                )
            result = SemanticDistillationService(db, provider_registry).run_unit(
                args.project_id,
                hierarchy_unit_id=args.unit,
                manuscript_version_id=args.version,
                unit_type=args.unit_type,
            )
        elif command == "semantic-distill-incremental-plan":
            result = SemanticDistillationService(db, provider_registry).incremental_plan(
                args.project_id,
                args.version,
                base_manuscript_version_id=args.base_version,
                unit_type=args.unit_type,
            )
        elif command == "semantic-distill-incremental-run":
            if args.verify_provider:
                selection = provider_registry.selection()
                if not selection:
                    raise ValueError("select a provider and model before using --verify-provider")
                provider_registry.probe(
                    selection["providerId"],
                    depth="canary",
                    model_id=selection["modelId"],
                )
            result = SemanticDistillationService(db, provider_registry).run_incremental(
                args.project_id,
                args.version,
                base_manuscript_version_id=args.base_version,
                unit_type=args.unit_type,
            )
        elif command == "semantic-distill-incremental-show":
            result = studio.semantic_distillations.get_incremental_run(args.run_id)
            if not result:
                raise KeyError(args.run_id)
        elif command == "semantic-distill-incremental-replay":
            result = studio.semantic_distillations.replay_incremental_run(args.run_id)
        elif command == "semantic-distill-incremental-recover":
            result = studio.semantic_distillations.recover_incremental_runs(args.project_id)
        elif command == "semantic-candidates":
            result = studio.semantic_candidate_queue(
                args.project_id,
                semantic_kind=args.kind,
                review_status=args.review_status,
                manuscript_version_id=args.version,
                hierarchy_unit_id=args.unit,
                current_version_only=not args.all_versions,
                include_history=args.history,
                limit=args.limit,
            )
        elif command == "semantic-candidate-show":
            result = studio.get_semantic_candidate(args.project_id, args.revision_id, True)
            if not result:
                raise KeyError(args.revision_id)
        elif command == "semantic-candidate-review":
            result = studio.review_semantic_candidate(
                args.project_id,
                args.revision_id,
                args.decision,
                args.rationale,
                expected_decision_id=args.expected_decision,
            )
        elif command == "semantic-distillation-replay":
            result = studio.replay_semantic_distillation(args.batch_id)
        elif command == "semantic-distillation-recover":
            result = studio.recover_semantic_distillations(args.project_id)
        elif command == "semantic-review":
            review_store = SemanticReviewWorkbench(db)
            if args.semantic_review_command == "queue":
                result = review_store.projection(
                    args.project_id,
                    candidate_class=args.candidate_class,
                    story_object_type=args.story_object_type,
                    relationship_type=args.relationship_type,
                    review_status=args.review_status,
                    source_kind=args.source_kind,
                    current_version_only=args.current_version_only,
                )
            elif args.semantic_review_command == "append":
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise SemanticReviewError(
                        "semantic_review_input_invalid",
                        "semantic review append requires one JSON object",
                        status=400,
                    )
                result = review_store.append_review(
                    args.project_id,
                    request,
                    actor_id=args.actor,
                )
            elif args.semantic_review_command == "replay":
                result = review_store.replay(args.project_id, args.review_id)
            elif args.semantic_review_command == "recover":
                result = review_store.recover(args.project_id)
            else:
                raise SemanticReviewError(
                    "semantic_review_route_unknown",
                    "unknown semantic review command",
                    status=400,
                )
        elif command in {"card-answer-plan", "card-answer-run"}:
            if args.verify_provider:
                selection = provider_registry.selection()
                if not selection:
                    raise ValueError("select a provider and model before using --verify-provider")
                provider_registry.probe(
                    selection["providerId"],
                    depth="canary",
                    model_id=selection["modelId"],
                )
            service = CardAnswerService(db, provider_registry)
            options = {
                "manuscript_version_id": args.version,
                "hierarchy_unit_ids": args.unit,
                "cards_per_request": args.cards_per_request,
            }
            result = (
                service.plan(args.project_id, **options)
                if command == "card-answer-plan"
                else service.run(args.project_id, **options)
            )
        elif command == "card-answer-coverage":
            try:
                result = CardAnswerService(db, provider_registry).coverage(
                    args.project_id,
                    manuscript_version_id=args.version,
                    status=args.status,
                    view=args.view,
                    activation_bundle_id=args.activation_bundle,
                    deck=args.deck,
                    subdeck=args.subdeck,
                    tag_id=args.tag,
                )
            except CardAnswerError as error:
                emit({"ok": False, "code": error.code, "error": str(error)})
                return 2
        elif command == "storyboard-generation-inputs":
            result = StoryboardGenerationService(db, provider_registry).inputs(args.project_id)
        elif command == "storyboard-generate":
            if args.verify_provider:
                selection = provider_registry.selection()
                if not selection:
                    raise ValueError("select a provider and model before using --verify-provider")
                provider_registry.probe(
                    selection["providerId"],
                    depth="canary",
                    model_id=selection["modelId"],
                )
            result = StoryboardGenerationService(db, provider_registry).generate(
                args.project_id,
                generation_key=args.generation_key,
                source_unit_ids=args.source_unit,
                semantic_candidate_revision_ids=args.semantic_candidate,
                card_protocol_run_ids=args.card_run,
            )
        elif command == "storyboard-workbench":
            try:
                result = execute_storyboard_workbench_command(
                    db,
                    args,
                    load_json_arg,
                )
            except StoryboardWorkbenchError as error:
                emit(error.document())
                return 2
        elif command == "media-handoff":
            try:
                result = execute_media_handoff_command(
                    db,
                    args,
                    load_json_arg,
                )
            except MediaHandoffError as error:
                emit(error.document())
                return 2
        elif command == "reverse-outline":
            try:
                store = ReverseOutlineStore(db)
                subcommand = args.reverse_outline_command
                if subcommand == "show":
                    result = store.projection(args.project_id)
                elif subcommand == "plan-list":
                    result = store.list_plans(args.project_id)
                elif subcommand == "plan-create":
                    request = load_json_arg(args.request)
                    if not isinstance(request, dict):
                        raise ReverseOutlineError(
                            "reverse_outline_input_invalid",
                            "reverse-outline plan request must resolve to one JSON object",
                            status=400,
                        )
                    result = store.create_plan(
                        args.project_id,
                        request,
                        actor_id=args.actor,
                    )
                elif subcommand == "plan-show":
                    result = store.get_plan(
                        args.project_id,
                        args.plan_id,
                        include_events=True,
                    )
                    if result is None:
                        raise ReverseOutlineError(
                            "reverse_outline_plan_unknown",
                            "reverse-outline plan does not belong to the project",
                            status=404,
                        )
                elif subcommand == "plan-replay":
                    result = store.replay_plan(args.project_id, args.plan_id)
                elif subcommand == "plan-action":
                    request = load_json_arg(args.request)
                    if not isinstance(request, dict):
                        raise ReverseOutlineError(
                            "reverse_outline_input_invalid",
                            "reverse-outline plan event request must resolve to one JSON object",
                            status=400,
                        )
                    result = plan_action_from_request(
                        store,
                        args.project_id,
                        args.plan_id,
                        request,
                        actor_id=args.actor,
                    )
                else:
                    raise ReverseOutlineError(
                        "reverse_outline_input_invalid",
                        "unknown reverse-outline command",
                        status=400,
                    )
            except ReverseOutlineError as error:
                emit(error.document())
                return 2
        elif command == "revision-pass":
            service = RevisionPassService(db)
            subcommand = args.revision_pass_command
            if subcommand == "status":
                result = service.inspect(args.project_id)
            elif subcommand == "start":
                result = service.start(args.project_id, initial_pass_id=args.pass_id)
            elif subcommand == "transition":
                result = service.move(
                    args.project_id,
                    args.to_pass_id,
                    expected_transition_id=args.expected_transition,
                    reason=args.reason,
                    rebase=args.rebase,
                )
            elif subcommand == "evaluate":
                result = service.evaluate(args.project_id, load_json_arg(args.request, {}))
            elif subcommand == "history":
                result = service.history(
                    args.project_id,
                    include_decisions=not args.without_decisions,
                )
            elif subcommand == "replay":
                result = service.replay(args.project_id, args.evaluation_id)
            else:
                result = service.recover(args.project_id)
        elif command == "opportunity":
            store = OpportunityWorkflowStore(db)
            subcommand = args.opportunity_command
            if subcommand == "status":
                result = store.projection(args.project_id)
            elif subcommand == "show":
                result = store.get(args.project_id, args.ticket_id)
                if result is None:
                    raise OpportunityWorkflowError(
                        "opportunity_workflow_ticket_unknown",
                        "opportunity ticket does not belong to this project",
                        status=404,
                    )
            elif subcommand == "recover":
                result = store.recover(args.project_id)
            else:
                current = store.get(args.project_id, args.ticket_id)
                if current is None:
                    raise OpportunityWorkflowError(
                        "opportunity_workflow_ticket_unknown",
                        "opportunity ticket does not belong to this project",
                        status=404,
                    )
                expected_tail = args.expected_tail
                if expected_tail in {None, "none", "null"}:
                    expected_tail = current["tailEventDigest"]
                request = {
                    "toState": args.to_state,
                    "reason": args.reason,
                    "expectedTailEventDigest": expected_tail,
                }
                if args.priority is not None:
                    request["authorPriority"] = args.priority
                result = store.transition(
                    args.project_id,
                    args.ticket_id,
                    request,
                    actor_id=args.actor,
                )
        elif command == "revision-control":
            store = BranchDiffStore(db, ContentArtifactStore(db))
            subcommand = args.revision_control_command
            if subcommand == "head":
                result = revision_head_document(db, args.project_id, store)
            elif subcommand == "branch-list":
                result = store.list_branches(args.project_id)
            elif subcommand == "branch-create":
                assert_revision_record_project(
                    db,
                    "branch",
                    args.branch_id,
                    args.project_id,
                )
                result = store.create_branch(
                    args.project_id,
                    args.branch_id,
                    args.branch_key,
                    baseline_snapshot_reference_id=args.baseline_snapshot,
                    expected_head_version_id=args.expected_head_version,
                    expected_head_digest=args.expected_head_digest,
                    actor_id=REVISION_HUMAN_ACTOR,
                )
            elif subcommand == "branch-show":
                result = store.get_branch(
                    args.project_id,
                    args.branch_id,
                    include_diffs=not args.without_diffs,
                )
                if result is None:
                    raise BranchDiffError(
                        "branch_diff_branch_unknown",
                        "branch does not belong to the project",
                        status=404,
                    )
            elif subcommand == "diff-propose":
                assert_revision_record_project(
                    db,
                    "diff",
                    args.diff_id,
                    args.project_id,
                )
                scope = load_json_arg(args.scope)
                semantic_summary = load_json_arg(args.semantic_summary)
                result = store.propose_diff(
                    args.project_id,
                    args.branch_id,
                    args.diff_id,
                    target_snapshot_reference_id=args.target_snapshot,
                    diff_reference_id=args.diff_reference,
                    expected_head_version_id=args.expected_head_version,
                    expected_head_digest=args.expected_head_digest,
                    expected_parent_diff_id=args.expected_parent_diff,
                    scope=scope,
                    affected_story_object_ids=split_cli_values(
                        args.affected_story_object
                    ),
                    semantic_summary=semantic_summary,
                    actor_id=REVISION_HUMAN_ACTOR,
                )
            elif subcommand == "diff-show":
                result = store.get_diff(args.project_id, args.diff_id)
                if result is None:
                    raise BranchDiffError(
                        "branch_diff_diff_unknown",
                        "branch diff does not belong to the project",
                        status=404,
                    )
            elif subcommand == "diff-replay":
                result = store.replay_diff(args.project_id, args.diff_id)
            elif subcommand == "rollback-propose":
                assert_revision_record_project(
                    db,
                    "rollback",
                    args.rollback_id,
                    args.project_id,
                )
                result = store.propose_rollback(
                    args.project_id,
                    args.rollback_id,
                    args.target_version_id,
                    target_snapshot_reference_id=args.target_snapshot,
                    expected_head_version_id=args.expected_head_version,
                    expected_head_digest=args.expected_head_digest,
                    reason=args.reason,
                    actor_id=REVISION_HUMAN_ACTOR,
                )
            elif subcommand == "rollback-show":
                result = store.get_rollback(args.project_id, args.rollback_id)
                if result is None:
                    raise BranchDiffError(
                        "branch_diff_rollback_unknown",
                        "rollback proposal does not belong to the project",
                        status=404,
                    )
            elif subcommand == "decide":
                result = decide_revision_head(
                    store,
                    args.project_id,
                    args.decision_id,
                    args.proposal_type,
                    args.proposal_id,
                    args.decision,
                    expected_head_version_id=args.expected_head_version,
                    expected_head_digest=args.expected_head_digest,
                    expected_decision_id=args.expected_decision_id,
                    expected_decision_digest=args.expected_decision_digest,
                    rationale=args.rationale,
                    actor_id=REVISION_HUMAN_ACTOR,
                )
            elif subcommand == "decision-show":
                result = store.get_decision(args.project_id, args.decision_id)
                if result is None:
                    raise BranchDiffError(
                        "branch_diff_decision_unknown",
                        "accepted-head decision does not belong to the project",
                        status=404,
                    )
            elif subcommand == "history":
                result = revision_head_history(
                    store,
                    args.project_id,
                    after_sequence=args.after_sequence,
                    limit=args.limit,
                )
            else:
                result = store.recover(args.project_id)
        elif command == "patch-preview":
            store = PatchPreviewStore(
                db,
                BranchDiffStore(db, ContentArtifactStore(db)),
            )
            subcommand = args.patch_preview_command
            if subcommand == "template":
                result = store.template(args.project_id, args.diff_id)
            elif subcommand == "list":
                result = store.list(args.project_id)
            elif subcommand == "create":
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise PatchPreviewError(
                        "patch_preview_input_invalid",
                        "patch preview create request must resolve to one JSON object",
                        status=400,
                    )
                result = store.create(
                    args.project_id,
                    request,
                    actor_id=REVISION_HUMAN_ACTOR,
                )
            elif subcommand == "show":
                result = store.preview(
                    args.project_id,
                    args.proposal_id,
                    revision_id=args.revision,
                )
            elif subcommand == "revise":
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise PatchPreviewError(
                        "patch_preview_input_invalid",
                        "patch preview revision request must resolve to one JSON object",
                        status=400,
                    )
                result = store.revise(
                    args.project_id,
                    args.proposal_id,
                    request,
                    actor_id=REVISION_HUMAN_ACTOR,
                )
            else:
                result = store.replay(args.project_id, args.proposal_id)
        elif command == "partial-merge":
            artifacts = ContentArtifactStore(db)
            branches = BranchDiffStore(db, artifacts)
            previews = PatchPreviewStore(db, branches)
            store = PartialMergeStore(
                db,
                branches,
                previews,
            )
            subcommand = args.partial_merge_command
            if subcommand == "template":
                result = store.template(
                    args.project_id,
                    args.patch_preview_proposal_id,
                )
            elif subcommand == "list":
                result = store.list(args.project_id)
            elif subcommand in {"create", "revise"}:
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise PartialMergeError(
                        "partial_merge_input_invalid",
                        "partial merge request must resolve to one JSON object",
                        status=400,
                    )
                if subcommand == "create":
                    result = store.create(
                        args.project_id,
                        request,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
                else:
                    result = store.revise(
                        args.project_id,
                        args.partial_merge_id,
                        request,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
            elif subcommand == "show":
                result = store.get(
                    args.project_id,
                    args.partial_merge_id,
                    revision_id=args.revision,
                )
            elif subcommand == "replay":
                result = store.replay(
                    args.project_id,
                    args.partial_merge_id,
                )
            elif subcommand == "recover":
                result = store.recover(args.project_id)
            else:
                writer = WriterGenerationStore(
                    db,
                    provider_registry,
                    artifact_store=artifacts,
                    branch_store=branches,
                    preview_store=previews,
                )
                rewrites = RewriteVariantStore(
                    db,
                    writer,
                    artifact_store=artifacts,
                    branch_store=branches,
                )
                sentinels = ContinuitySentinelStore(
                    db,
                    artifacts,
                    branches,
                    previews,
                )
                acceptance_store = PartialMergeAcceptanceStore(
                    db,
                    store,
                    rewrites,
                    sentinels,
                    RewriteReviewService(
                        rewrites,
                        sentinels,
                        preview_store=previews,
                        branch_store=branches,
                        writer_store=writer,
                        authority_store=branches.tool_authority,
                    ),
                )
                if subcommand == "accept":
                    request = load_json_arg(args.request)
                    if not isinstance(request, dict):
                        raise PartialMergeAcceptanceError(
                            "partial_merge_acceptance_contract_invalid",
                            "partial acceptance request must resolve to one JSON object",
                            status=400,
                        )
                    result = acceptance_store.accept(
                        args.project_id,
                        args.partial_merge_id,
                        request,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
                elif subcommand == "acceptance-show":
                    result = acceptance_store.get(
                        args.project_id,
                        args.acceptance_id,
                    )
                elif subcommand == "acceptance-replay":
                    result = acceptance_store.replay(
                        args.project_id,
                        args.acceptance_id,
                    )
                elif subcommand == "acceptance-recover":
                    result = acceptance_store.recover(args.project_id)
                elif subcommand == "acceptance-sentinel-template":
                    result = acceptance_store.derived_sentinel_template(
                        args.project_id,
                        args.acceptance_id,
                    )
                elif subcommand == "acceptance-sentinel-append":
                    command_value = load_json_arg(args.command)
                    if not isinstance(command_value, dict):
                        raise PartialMergeAcceptanceError(
                            "partial_merge_derived_sentinel_contract_invalid",
                            "derived Sentinel command must resolve to one JSON object",
                            status=400,
                        )
                    result = acceptance_store.append_derived_sentinel(
                        args.project_id,
                        args.acceptance_id,
                        command_value,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
                elif subcommand == "acceptance-sentinel-replay":
                    result = acceptance_store.replay_derived_sentinel(
                        args.project_id,
                        args.acceptance_id,
                    )
                elif subcommand == "acceptance-orphans":
                    result = acceptance_store.scan_orphans(args.project_id)
                else:
                    request = load_json_arg(args.request)
                    if not isinstance(request, dict):
                        raise PartialMergeAcceptanceError(
                            "partial_merge_orphan_disposition_contract_invalid",
                            "orphan disposition request must resolve to one JSON object",
                            status=400,
                        )
                    result = acceptance_store.dispose_orphan(
                        args.project_id,
                        request,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
        elif command == "writer-generation":
            artifacts = ContentArtifactStore(db)
            branches = BranchDiffStore(db, artifacts)
            store = WriterGenerationStore(
                db,
                provider_registry,
                artifact_store=artifacts,
                branch_store=branches,
                preview_store=PatchPreviewStore(db, branches),
            )
            subcommand = args.writer_generation_command
            if subcommand == "template":
                result = store.template(
                    args.project_id,
                    revision_transaction_id=args.revision_transaction_id,
                    accepted_proposal_id=args.accepted_proposal_id,
                    patch_preview_proposal_id=args.patch_preview_proposal_id,
                    patch_preview_revision_id=args.patch_preview_revision_id,
                )
            elif subcommand == "generate":
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise WriterGenerationError(
                        "writer_generation_contract_invalid",
                        "Writer generation requires one closed command JSON object",
                        status=400,
                    )
                if args.verify_provider:
                    selection = provider_registry.selection()
                    if not selection:
                        raise WriterGenerationError(
                            "writer_generation_provider_unverified",
                            "Select a provider and model before using --verify-provider",
                            status=409,
                        )
                    provider_registry.probe(
                        selection["providerId"],
                        depth="canary",
                        model_id=selection["modelId"],
                    )
                result = store.generate(
                    args.project_id,
                    request,
                    actor_id="requester:cli",
                )
            elif subcommand == "list":
                result = store.list(args.project_id)
            elif subcommand == "show":
                result = store.get(args.project_id, args.generation_id)
                if result is None:
                    raise WriterGenerationError(
                        "writer_generation_unknown",
                        "Writer generation was not found",
                        status=404,
                    )
            elif subcommand == "replay":
                result = store.replay(args.project_id, args.generation_id)
            else:
                result = store.recover(args.project_id)
        elif command == "continuity-sentinel":
            artifacts = ContentArtifactStore(db)
            branches = BranchDiffStore(db, artifacts)
            store = ContinuitySentinelStore(
                db,
                artifacts,
                branches,
                PatchPreviewStore(db, branches),
            )
            subcommand = args.continuity_sentinel_command
            if subcommand == "template":
                result = store.template(args.project_id, args.writer_variant_id)
            elif subcommand == "list":
                result = store.list(args.project_id)
            elif subcommand == "show":
                result = store.get(
                    args.project_id,
                    args.sentinel_id,
                    revision_id=args.revision,
                )
                if result is None:
                    raise ContinuitySentinelError(
                        "continuity_sentinel_unknown",
                        "Continuity Sentinel was not found",
                        status=404,
                    )
            elif subcommand == "append":
                request = load_json_arg(args.request)
                if not isinstance(request, dict):
                    raise ContinuitySentinelError(
                        "continuity_sentinel_contract_invalid",
                        "Continuity Sentinel append requires one closed command JSON object",
                        status=400,
                    )
                result = store.append(
                    args.project_id,
                    request,
                    actor_id="requester:local-cli",
                )
            elif subcommand == "replay":
                result = store.replay(args.project_id, args.sentinel_id)
            else:
                result = store.recover(args.project_id)
        elif command == "content-artifact":
            store = ContentArtifactStore(db)
            subcommand = args.content_artifact_command
            if subcommand == "put-snapshot":
                result = put_content_artifact_from_cli(
                    store,
                    args,
                    "manuscript-snapshot",
                )
            elif subcommand == "put-diff":
                result = put_content_artifact_from_cli(
                    store,
                    args,
                    "manuscript-diff",
                )
            elif subcommand == "list":
                result = store.list_references(
                    args.project_id,
                    artifact_kind=args.artifact_kind,
                    owner_type=args.owner_type,
                    owner_id=args.owner_id,
                    relation=args.relation,
                    limit=args.limit,
                )
            elif subcommand in {"inspect", "show"}:
                result = store.get_reference(args.project_id, args.reference_id)
                if result is None:
                    raise ArtifactStoreOwnershipError()
            elif subcommand == "read":
                result = content_artifact_read_document(
                    store,
                    args.project_id,
                    args.reference_id,
                    args.representation,
                )
            elif subcommand == "export":
                result = export_content_artifact_file(
                    store,
                    args.project_id,
                    args.reference_id,
                    args.destination,
                    overwrite=args.overwrite,
                )
            elif subcommand == "replay":
                result = store.replay_reference(args.project_id, args.reference_id)
            elif subcommand == "verify":
                result = store.verify_project(args.project_id)
            elif subcommand == "export-bundle":
                result = store.export_bundle(
                    args.project_id,
                    args.destination,
                    overwrite=args.overwrite,
                )
            else:
                result = store.restore_bundle(
                    args.bundle,
                    project_id=args.project_id,
                    actor_id=args.actor_id,
                )
        elif command == "workspace":
            result = studio.workspace(args.project_id)
        elif command == "hierarchy":
            result = studio.hierarchy_manifest(args.project_id, args.version, args.history)
        elif command == "hierarchy-correct":
            request = {
                "operation": args.operation,
                "manuscriptVersionId": args.version,
                "reason": args.reason,
                "expectedProjectionDigest": args.expected_digest,
            }
            if args.operation == "split":
                if len(args.unit) != 1 or args.offset is None:
                    raise ValueError("split requires exactly one --unit and --offset")
                request.update({
                    "unitId": args.unit[0],
                    "offset": args.offset,
                    "offsetBasis": args.offset_basis,
                })
            else:
                if len(args.unit) < 2:
                    raise ValueError("merge requires at least two --unit values")
                request.update({"unitIds": args.unit, "title": args.title})
            result = studio.correct_hierarchy(args.project_id, request)
        elif command == "story-objects":
            result = {"items": studio.story_objects(args.project_id, args.type)}
        elif command == "story-artifact-create":
            result = studio.create_story_artifact(
                args.project_id,
                args.artifact_type,
                args.stable_key,
                load_json_arg(args.payload),
                **story_artifact_cli_options(args, include_group=True),
            )
        elif command == "story-artifact-list":
            result = studio.list_story_artifacts(
                args.project_id,
                args.type,
                args.decision_state,
                args.alternative_group_id,
            )
        elif command == "story-artifact-show":
            result = studio.get_story_artifact(
                args.project_id,
                args.artifact_id,
                args.revision,
                args.history,
            )
            if not result:
                raise KeyError(args.artifact_id)
        elif command == "story-artifact-revise":
            result = studio.revise_story_artifact(
                args.project_id,
                args.artifact_id,
                args.expected_parent_revision_id,
                payload=load_json_arg(args.payload) if args.payload is not None else None,
                **story_artifact_cli_options(args),
            )
        elif command == "story-artifact-recover":
            result = studio.recover_storyboard_store(args.project_id, args.repair)
        elif command == "story-artifact-rebuild":
            result = studio.rebuild_storyboard_projection(args.project_id)
        elif command == "answers":
            result = {"items": studio.answers(args.project_id)}
        elif command == "route-preview":
            request = merge_request_options(load_json_arg(args.request, {}), {
                "projectId": args.project,
                "writing": args.writing,
                "context": args.context,
                "executionPath": args.execution_path,
                "cardIds": [item.strip() for item in args.cards.split(",") if item.strip()] if args.cards else None,
                "unitType": args.unit_type,
                "developmentStage": args.stage,
                "intentStatement": args.intent,
                "observedSymptoms": split_cli_values(args.symptom),
                "protectedInvariants": split_cli_values(args.protected_invariant),
                "satisfiedCardIds": split_cli_values(args.satisfied_card),
                "activationBundleIds": split_cli_values(args.activation_bundle),
            })
            if request.get("executionPath") == "verified-provider" and args.verify_provider:
                selection = provider_registry.selection()
                if not selection:
                    raise ValueError("select a provider and model before using --verify-provider")
                provider_registry.probe(
                    selection["providerId"], depth="canary", model_id=selection["modelId"]
                )
            result = engine.preview_route(request)
        elif command == "run":
            request = merge_request_options(load_json_arg(args.request, {}), {
                "projectId": args.project, "writing": args.writing, "context": args.context,
                "mode": args.mode, "unitType": args.unit_type, "developmentStage": args.stage,
                "executionPath": args.execution_path,
                "intentStatement": args.intent, "observedSymptoms": args.symptom,
                "cardIds": [item.strip() for item in args.cards.split(",") if item.strip()] if args.cards else None,
                "satisfiedCardIds": split_cli_values(args.satisfied_card),
                "activationBundleIds": split_cli_values(args.activation_bundle),
            })
            if request.get("executionPath") == "verified-provider" and args.verify_provider:
                selection = provider_registry.selection()
                if not selection:
                    raise ValueError("select a provider and model before using --verify-provider")
                provider_registry.probe(
                    selection["providerId"], depth="canary", model_id=selection["modelId"]
                )
            result = engine.run(request)
        elif command == "run-show":
            result = engine.get_run(args.run_id)
            if not result:
                raise KeyError(args.run_id)
        elif command == "proposal-decide":
            result = engine.decide_proposal(
                args.proposal_id,
                args.decision,
                args.rationale,
                actor_id=REVISION_HUMAN_ACTOR,
            )
        elif command == "events":
            items = db.all("SELECT * FROM events WHERE sequence>? ORDER BY sequence LIMIT ?", (args.after, min(args.limit, 1000)))
            for item in items:
                item["payload"] = json.loads(item.pop("payload_json"))
            result = {"items": items}
        else:
            raise ValueError(f"unknown command: {command}")
    emit(result)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ActivationBundleSourceAuditError as error:
        emit({"ok": False, **error.to_dict()})
        raise SystemExit(2)
    except AvatarExecutorError as error:
        emit(error.document())
        raise SystemExit(2)
    except AvatarCouncilError as error:
        emit(error.document())
        raise SystemExit(2)
    except AIJobError as error:
        emit(error.document())
        raise SystemExit(2)
    except ModeOrchestrationError as error:
        emit(error.document())
        raise SystemExit(2)
    except ToolAuthorityError as error:
        emit(error.document())
        raise SystemExit(2)
    except HeuristicSemanticMigrationError as error:
        emit(error.document())
        raise SystemExit(2)
    except OpportunityWorkflowError as error:
        emit({"ok": False, **error.to_dict()})
        raise SystemExit(2)
    except RewriteVariantError as error:
        emit(error.document())
        raise SystemExit(2)
    except RewriteReviewError as error:
        emit(error.document())
        raise SystemExit(2)
    except BranchDiffError as error:
        emit(error.document())
        raise SystemExit(2)
    except PatchPreviewError as error:
        emit(error.document())
        raise SystemExit(2)
    except PartialMergeAcceptanceError as error:
        emit(error.document())
        raise SystemExit(2)
    except PartialMergeError as error:
        emit(error.document())
        raise SystemExit(2)
    except WriterGenerationError as error:
        emit(error.document())
        raise SystemExit(2)
    except ContinuitySentinelError as error:
        emit(error.document())
        raise SystemExit(2)
    except SemanticReviewError as error:
        emit(error.document())
        raise SystemExit(2)
    except ExperienceIntegrityError as error:
        emit(error.document())
        raise SystemExit(2)
    except MemoryIntegrityError as error:
        emit(error.document())
        raise SystemExit(2)
    except MemoryBridgeError as error:
        emit(error.document())
        raise SystemExit(2)
    except WisdomCandidateError as error:
        emit(error.document())
        raise SystemExit(2)
    except EvidenceAnchorError as error:
        emit(error.document())
        raise SystemExit(2)
    except CausalityGraphError as error:
        emit(error.document())
        raise SystemExit(2)
    except BlindEvaluationError as error:
        emit(error.document())
        raise SystemExit(2)
    except ArtifactStoreError as error:
        emit({"ok": False, "code": error.code, "error": str(error)})
        raise SystemExit(2)
    except WorkspaceBackupError as error:
        emit(error.document())
        raise SystemExit(2)
    except ProjectBundleError as error:
        emit(error.document())
        raise SystemExit(2)
    except (RevisionPassStoreError, RevisionPassPolicyError) as error:
        emit(error.document())
        raise SystemExit(2)
    except SourceRegistryError as error:
        emit({"ok": False, **error.to_dict()})
        raise SystemExit(2)
    except SubdeckTaxonomyError as error:
        emit({"ok": False, **error.to_dict()})
        raise SystemExit(2)
    except TagRegistryError as error:
        emit({"ok": False, **error.to_dict()})
        raise SystemExit(2)
    except (KeyError, ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        emit({"ok": False, "error": str(error)})
        raise SystemExit(2)
