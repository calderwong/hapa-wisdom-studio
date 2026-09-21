from __future__ import annotations

import json
import base64
import binascii
import collections
import hashlib
import hmac
import ipaddress
import mimetypes
import os
import re
import secrets
import socket
import ssl
import stat
import sys
import tempfile
import threading
import time
import urllib.parse
from dataclasses import dataclass
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .activation_bundles import ActivationBundleRegistry, ActivationBundleSourceAuditError
from .agent_registry import AgentRegistryClient
from .agent_telemetry import AgentTelemetryError, project_agent_telemetry
from .analysis import DEFAULT_ROSTER, WisdomEngine
from .ai_job_runtime import AIJobRuntime
from .ai_job_surfaces import handle_ai_job_get, handle_ai_job_post
from .ai_jobs import AIJobError
from .avatar_executor import AvatarExecutorError, HermesAvatarExecutor
from .avatar_councils import AvatarCouncilError
from .avatar_council_surfaces import (
    handle_avatar_council_get,
    handle_avatar_council_post,
)
from .card_answer_service import CardAnswerService
from .card_answers import CardAnswerError
from .card_quality import (
    default_card_reasoning_quality_suite,
    evaluate_card_reasoning_quality,
)
from .cards import CardCatalog
from .card_protocol import CardProtocolError
from .causality_graph import CausalityGraphError, CausalityGraphStore
from .causality_surfaces import (
    append_causality_graph_from_request,
    scoped_causality_graph,
    scoped_causality_replay,
)
from .character_workspace import CharacterWorkspace, CharacterWorkspaceError
from .diagnostic_heatmaps import DiagnosticHeatmapError, DiagnosticHeatmapProjection
from .continuity_sentinel import ContinuitySentinelError, ContinuitySentinelStore
from .artifact_store import (
    ArtifactStoreError,
    ArtifactStoreOwnershipError,
    ContentArtifactStore,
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
from .cards import digest_text
from .db import Database, default_db_path, json_load, utc_now
from .distillation_service import SemanticDistillationService
from .distillation_store import StaleDistillationReviewError
from .experience_store import ExperienceIntegrityError, ExperienceStore
from .experience_surfaces import (
    EXPERIENCE_HUMAN_ACTOR,
    assert_experience_scope,
    closed_cursor_body,
    scoped_experience_event,
    validate_human_experience_request,
)
from .evidence_anchor_rebase import EvidenceAnchorError, EvidenceAnchorRebaseStore
from .heuristic_semantic_migration import HeuristicSemanticMigrationError
from .heuristic_semantic_migration_surfaces import (
    handle_heuristic_semantic_migration_get,
    handle_heuristic_semantic_migration_post,
)
from .memory import MemoryIntegrityError
from .memory_surfaces import handle_memory_get, handle_memory_post
from .knowledge_belief_state import KnowledgeBeliefStateStore, KnowledgeStateError
from .knowledge_state_surfaces import (
    scoped_dramatic_irony,
    scoped_knowledge_history,
    scoped_knowledge_model,
    scoped_knowledge_replay,
    scoped_knowledge_state,
    scoped_knowledge_tickets,
)
from .media_handoffs import MediaHandoffError
from .media_handoff_surfaces import (
    handle_media_handoff_get,
    handle_media_handoff_post,
)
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
from .providers import ProviderRegistry, ProviderRuntimeError
from .public_docs import PublicDocsError, list_public_docs, read_public_doc
from .patch_preview import PatchPreviewError, PatchPreviewStore
from .partial_merge import PartialMergeError, PartialMergeStore
from .partial_merge_acceptance import (
    PartialMergeAcceptanceError,
    PartialMergeAcceptanceStore,
)
from .project_bundle import ProjectBundle, ProjectBundleError
from .mode_orchestrator import (
    ModeOrchestrationError,
    ModeOrchestrator,
    StudioModeBackend,
    mode_orchestration_readiness,
)
from .mode_surfaces import handle_mode_get, handle_mode_post
from .narrative_threads import NarrativeThreadError, NarrativeThreadStore
from .opportunity_workflow import OpportunityWorkflowError, OpportunityWorkflowStore
from .readiness import ALL_MODES, UnavailableModeError, current_readiness
from .reverse_outline import (
    ReverseOutlineError,
    ReverseOutlineStore,
    plan_action_from_request,
)
from .rewrite_variant_store import RewriteVariantError, RewriteVariantStore
from .rewrite_review import (
    RewriteReviewError,
    RewriteReviewService,
    build_rewrite_review_service,
)
from .rewrite_variant_surfaces import (
    handle_rewrite_variant_get,
    handle_rewrite_variant_post,
)
from .revision_pass_service import RevisionPassService
from .revision_pass_store import RevisionPassStoreError
from .revision_passes import RevisionPassPolicyError
from .source_registry import SourceRegistry, SourceRegistryError
from .semantic_quality import SemanticQualityError, evaluate_semantic_quality
from .semantic_quality_reference import (
    EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST,
    EXPECTED_SEMANTIC_QUALITY_REFERENCE_SUITE_DIGEST,
    SEMANTIC_QUALITY_REFERENCE_SCOPE,
    replay_semantic_quality_reference,
    semantic_quality_reference_report,
)
from .semantic_review_workbench import (
    SemanticReviewError,
    SemanticReviewWorkbench,
)
from .subdeck_taxonomy import (
    EXPECTED_TAXONOMY_SHA256,
    SubdeckTaxonomy,
    SubdeckTaxonomyError,
)
from .tag_registry import TagRegistry, TagRegistryError
from .tool_authority import ToolAuthorityError, ToolAuthorityStore
from .tool_authority_surfaces import handle_tool_authority_get
from .story import MAX_INGEST_BYTES, StoryStudio, validate_source_name
from .storyboard import StaleStoryArtifactError, StoryboardError
from .storyboard_generator import StoryboardGenerationError
from .storyboard_service import StoryboardGenerationService
from .storyboard_workbench import StoryboardWorkbenchError
from .storyboard_workbench_surfaces import (
    handle_storyboard_workbench_get,
    handle_storyboard_workbench_post,
)
from .temporal_model import TemporalModelError, TemporalModelStore
from .temporal_surfaces import (
    scoped_temporal_history,
    scoped_temporal_model,
    scoped_temporal_replay,
    scoped_temporal_tickets,
)
from .writer_generation import WriterGenerationError, WriterGenerationStore
from .wisdom_candidates import WisdomCandidateError


CAPABILITIES = {
    "schemaVersion": "hapa.capabilities.v1",
    "nodeId": "hapa-wisdom-studio",
    "version": __version__,
    "features": [
        "wisdom-card-catalog", "text-manuscript-ingestion", "deterministic-candidate-extraction",
        "explicit-card-route-validation", "verified-semantic-card-routing", "honest-no-card-routing",
        "avatar-role-templates", "revision-transaction-packaging", "story-object-revisions",
        "append-only-card-experience", "hash-linked-card-experience-v2",
        "content-addressed-codex-memory-import", "append-only-experience-occurrences",
        "exact-unicode-evidence-capsules", "independent-red-blue-green-memory-lenses",
        "recursive-bounded-memory-compaction", "orientation-only-context-packet-compilation",
        "deterministic-memory-replay", "authenticated-memory-api-cli-parity",
        "body-free-portable-memory-manifests", "read-only-memory-rebuild-rollback-verification",
        "accessible-memory-chronology-semantic-zoom",
        "experience-correction-and-supersession", "deterministic-card-health-replay-and-recovery",
        "lineage-events", "ui-api-cli-parity", "provider-neutral-avatar-contract",
        "provider-adapter-runtime", "semantic-output-contracts", "append-only-semantic-ledger",
        "provider-backed-card-reasoning", "sealed-card-protocol-runs",
        "source-audited-activation-bundle-registry", "typed-card-relationship-registry", "deadlock-free-requires-gate",
        "stable-manuscript-hierarchy", "append-only-boundary-corrections",
        "character-engine-append-only-profile-workspace", "time-version-aware-character-relationship-network",
        "evidence-class-preserving-diagnostic-heatmaps",
        "durable-storyboard-artifact-store", "tamper-evident-storyboard-recovery",
        "provider-backed-semantic-distillation", "semantic-candidate-review-queue",
        "cross-object-semantic-review-workbench", "append-only-semantic-review-lineage",
        "semantic-review-ui-api-cli-parity", "accessible-semantic-review-queue",
        "digest-neighborhood-incremental-semantic-distillation",
        "agent-registry-identity-resolution",
        "hermes-avatar-executor-binding", "append-only-avatar-execution-ledger",
        "bounded-avatar-approval-cancel-timeout", "sealed-avatar-provider-output",
        "observable-avatar-council-roster", "independently-sealed-avatar-council-results",
        "avatar-council-ui-api-cli-parity", "visible-avatar-council-failure-and-dissent",
        "append-only-avatar-council-retry-lineage", "avatar-council-restart-recovery",
        "avatar-council-recovery-ui-api-cli-parity", "avatar-recovery-zero-experience-duplication",
        "all-card-answer-coverage", "exact-current-card-answer-coverage-debt",
        "faceted-card-answer-exploration", "urgent-defect-first-card-answer-priority",
        "card-guided-storyboard-generation",
        "macro-to-micro-revision-pass-gates", "append-only-revision-pass-ledger",
        "append-only-opportunity-workflow", "one-active-transaction-per-narrative-unit",
        "content-addressed-artifact-store", "explicit-verified-artifact-reads",
        "portable-artifact-bundle-export-restore", "project-scoped-private-public-portable-bundles",
        "append-only-revision-branch-control", "explicit-human-accepted-head-decisions",
        "exact-patch-impact-preview", "append-only-human-patch-proposal-edits",
        "forbidden-patch-operation-blocking", "patch-preview-ui-api-cli-parity",
        "explicit-partial-merge-selections", "append-only-partial-merge-lineage",
        "bounded-discard-follow-up-records", "original-diff-acceptance-guard",
        "partial-merge-ui-api-cli-parity",
        "trusted-partial-derived-materialization",
        "explicit-partial-derived-accepted-head-decision",
        "partial-merge-acceptance-api-cli-parity",
        "post-materialization-derived-continuity-reassessment",
        "deterministic-inert-partial-materialization-orphan-disposition",
        "verified-bounded-prose-generation", "exact-span-writer-permissions",
        "trusted-writer-variant-sealing", "append-only-writer-variant-lineage",
        "writer-generation-ui-api-cli-parity",
        "durable-editable-rewrite-variant-custody", "exact-span-rewrite-variant-branches",
        "rewrite-variant-ui-api-cli-parity",
        "trusted-read-only-rewrite-review", "rewrite-review-ui-api-cli-parity",
        "post-generation-continuity-sentinel", "explicit-modular-story-state-propagation",
        "writer-variant-continuity-acceptance-guard", "append-only-continuity-sentinel-replay-recovery",
        "continuity-sentinel-ui-api-cli-parity",
        "restart-safe-durable-ai-jobs", "append-only-ai-job-attempt-lineage",
        "semantic-card-storyboard-rewrite-job-checkpoints", "ai-job-ui-api-cli-parity",
        "distinct-creative-mode-orchestration", "append-only-mode-execution-receipts",
        "mode-orchestration-ui-api-cli-parity",
        "source-synchronized-reverse-outline", "append-only-reverse-outline-reorder-plans",
        "accessible-reverse-outline-reordering",
        "durable-storyboard-workbench-commands", "restart-safe-storyboard-workbench-checkpoints",
        "storyboard-workbench-api-cli-parity",
        "provenance-complete-draft-media-handoffs", "append-only-media-owner-receipts",
        "media-handoff-ui-api-cli-parity", "explicit-media-cancellation-acknowledgement",
        "truth-axis-m6-status-publication", "m6-status-ui-api-cli-parity",
        "release-reconciled-documentation", "portable-memory-export-verification",
        "audience-matched-blind-revision-evaluation", "delayed-unblinding-four-role-review",
        "exact-quote-blind-evaluation-evidence", "blind-evaluation-ui-api-cli-parity",
        "immutable-source-registry", "opaque-source-citations", "deterministic-source-registry-replay",
        "canonical-wisdom-tag-registry", "opaque-tag-source-locators", "deterministic-tag-registry-replay",
        "closed-role-action-tool-authority", "append-only-body-free-authority-audit",
        "exact-human-authorized-external-mutation", "tool-authority-ui-api-cli-parity",
        "append-only-heuristic-semantic-migration", "mixed-legacy-semantic-projection",
        "exact-provider-revision-successors", "heuristic-semantic-migration-ui-api-cli-parity",
        "frozen-subdeck-learning-taxonomy", "exact-subdeck-label-learning-navigation",
        "deterministic-subdeck-taxonomy-replay",
        "tamper-evident-card-experience-ledger", "deterministic-card-health-replay",
        "immutable-evidence-anchors", "deterministic-evidence-anchor-rebase",
        "append-only-human-evidence-rebase-review", "read-only-evidence-anchor-recovery",
        "semantic-extraction-quality-evaluation", "body-free-semantic-quality-reports",
        "deterministic-synthetic-semantic-quality-reference-replay",
        "immutable-causality-graph-revisions", "evidence-bound-typed-causality-analysis",
        "deterministic-causality-graph-replay-and-recovery", "body-free-causality-selection-sync",
        "append-only-story-discourse-temporal-models", "body-free-temporal-workspace",
        "deterministic-temporal-model-replay", "inspectable-temporal-conflict-tickets",
        "append-only-narrative-thread-ledger", "source-linked-promise-thread-workspace",
        "deterministic-narrative-thread-replay", "inspectable-narrative-thread-alerts",
        "append-only-knowledge-belief-models", "point-in-time-pov-knowledge-matrix",
        "evidence-backed-pov-gap-candidates", "protected-strategic-withholding",
        "deterministic-knowledge-state-replay", "inspectable-knowledge-conflict-tickets",
        "body-free-project-agent-telemetry", "project-scoped-cost-to-gain-observability",
        "agent-runtime-degraded-state-visibility",
        "applicable-stack-parity-audit", "standard-smoke-receipt",
        "in-app-documentation-viewer", "allowlisted-read-only-public-docs",
        "bounded-local-manuscript-format-adapters",
        "same-origin-session-csrf-protection", "bounded-http-request-security",
        "tls-required-non-loopback-binding",
    ],
    "plannedFeatures": [],
    "frozenDigests": {
        "subdeckLearningTaxonomySha256": EXPECTED_TAXONOMY_SHA256,
        "semanticQualityReferenceSuiteSha256": EXPECTED_SEMANTIC_QUALITY_REFERENCE_SUITE_DIGEST,
        "semanticQualityReferenceReportSha256": EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST,
    },
    "declaredModes": list(ALL_MODES),
    "truthBoundary": {
        "deterministic": "Chunking, candidate extraction, routing, evidence matching, and transaction packaging.",
        "sourceRegistry": "S1-S6, exact local spans, catalog labels, and report-local opaque markers are digest-pinned. External citation targets remain unresolved; absolute custody paths never enter public payloads.",
        "tagRegistry": "Original Group Tags labels and order remain exact source facts. Canonical IDs apply only frozen normalization and four audited inflection redirects; acronym long forms are curator lookup aliases, and category/family facets are Deck/Subdeck projections rather than inferred taxonomy.",
        "subdeckLearningTaxonomy": "Every exact source Subdeck label remains unchanged and source ordered. Five tracks, twenty primary learning families, twelve secondary facets, placement rationales, and ordering are frozen Hapa Wisdom Studio curation; Hapa Anvil may consume the immutable envelope but does not become its source authority.",
        "cardExperience": "Experience v2 is a per-project/Card hash chain with exact Card-revision and provenance bindings. Corrections and supersessions append new events; replay and recovery never rewrite historical events or expose raw manuscript prose.",
        "evidenceAnchors": "Exact source quotes are sealed once against immutable owner, manuscript, snapshot, hierarchy, offset, and chunk digests. Rebases and authenticated-human reviews append separate records; public non-anchor views retain sealed digests but never echo quote text, move the accepted head, or mutate the owner.",
        "contentArtifacts": "Large snapshots and diffs cross the API only through project-scoped content-addressed references. Explicit reads, replay, bundle restore, and revision controls re-hash bytes before trust.",
        "revisionControl": "Branches, diffs, and rollback proposals are inert. Only an authenticated human decision bound to the current accepted head and decision tail may append a new accepted manuscript version.",
        "patchPreview": "Exact BranchDiff prose spans and independently derived Story Object, thread, timeline, knowledge, world, and continuity dependencies are previewed as append-only human-editable proposals. Candidate continuity remains unknown; preview never applies prose, revises state, starts a trial, invokes a provider or Avatar, promotes canon, or moves the accepted head.",
        "writerGeneration": "A current separately verified provider-model may propose prose only inside selected exact Patch Preview spans from an accepted Revision Transaction. Trusted code reconstructs peer branch variants, proves untouched regions and verbatim guards, and records provider/model participation honestly. Semantic preservation and literary quality remain pending independent evaluation; no merge, accepted-head write, canon write, state write, or Avatar claim is permitted.",
        "rewriteVariants": "Each append-only Rewrite Variant captures one exact sealed Writer variant, its accepted base and target spans, Card/protocol/semantic/provider lineage, and any exact Enhance or Generate Mode receipt. Requester edits reconstruct a new isolated peer branch only inside every original source slot; explicit rollback appends a historical pointer. These editable projections do not impersonate Writer output or Continuity Sentinel eligibility, and no operation merges or applies prose, creates or moves an accepted head, promotes canon, mutates Story state or Card Experience, invokes an Avatar, or writes an external system.",
        "rewriteReview": "The trusted review projection joins exact sealed Rewrite Variant, Writer, BranchDiff, Patch Preview, Card, Mode, Continuity Sentinel, Story Object, and Tool Authority lineage. Missing or invalid required links fail closed and unassessed semantic or continuity state stays explicit; review never accepts, merges, applies, invokes a provider or Avatar, or mutates the accepted head, canon, Story state, Card Experience, or an external system.",
        "toolAuthority": "A closed positive-only policy distinguishes read, propose, branch, merge, publish, and external mutation. Every reached policy decision appends a body-free allow/deny record bound to resolved identity, role, scope, action, policy, and exact digest-only target. Grants are necessary but never sufficient; accepted-head merge remains human-only, and publish or external mutation additionally requires an exact fresh one-time human authorization.",
        "heuristicSemanticMigration": "Legacy regex/tag-match Story Objects and Card answers remain immutable, recoverable, and truth-labeled. An authenticated human may append an exact mapping to a current provider-backed semantic revision; stale or ambiguous mappings fail closed, rollback appends history, and no operation rewrites either source, moves the accepted head, promotes canon, or claims Avatar participation.",
        "continuitySentinel": "Each append-only Sentinel revision binds one exact Writer variant, BranchDiff, Patch Preview revision, accepted Revision Transaction and base, selected Card run records, and constitution snapshot. It requires explicit evidence-backed coverage of character, relationship, world, timeline, inventory, injury, ability, knowledge, promises/open loops, causality, and canon constraints. Trusted thresholds may block merge eligibility, but a pass only permits a separate human review; it never mutates prose, story state, canon, the accepted head, external systems, or Avatar participation.",
        "durableAIJobs": "Semantic distillation, complete Card answers, independent Card councils, Card-guided storyboards, and bounded rewrite generation can run as exact append-only work units with attempt, checkpoint, retry, cancellation, recovery, and output lineage. Job completion coordinates proposal/candidate workflows only: it never accepts prose, moves the accepted head, promotes canon, appends Card Experience, proves Avatar participation, or claims remote provider cancellation.",
        "modeOrchestration": "Evaluate and Recommend remain Card-analysis-only; Storyboard remains proposed architecture; Enhance and Generate create only inert exact-span variants; Update requires an exact Patch Preview revision and records only an inert human selection. Every completed dispatch receives an append-only, replayable receipt. No mode receipt merges prose, moves the accepted head, promotes canon, or proves Avatar participation.",
        "reverseOutline": "Scene and Beat cards project exact accepted hierarchy/version IDs, Unicode offsets, and digests. Reordering appends an inert, reversible branch plan containing both source and proposed orders; undo/cancel append events. No reverse-outline operation edits source prose, hierarchy, canon, or the accepted head.",
        "blindEvaluation": "Reader profiles, randomized A/B sessions, exact-quote role assessments, seals, and replay are append-only and project-scoped. Reviewer packets conceal version IDs, branch names, change summaries, Advocate preferences, Card recommendations, and the A/B mapping until an explicit seal. Standard UI/API/CLI permit human readers only: typed provider/model/invocation IDs cannot prove participation without a trusted sealed blind-reader invocation verifier. Evaluation never accepts a revision, moves the accepted head, mutates canon, or proves Avatar participation.",
        "semanticLedger": "Validated candidate claims, relationships, and Card answers preserve exact source anchors and revision history; validation alone does not make them canon or prove Avatar participation.",
        "cardReasoning": "Verified providers may execute exact Card protocols and seal proposal-only findings; this is model participation, not Avatar identity or human acceptance.",
        "cardAnswerCoverage": "Every count and row binds the exact current 160-Card revision set. Missing or stale answers project as not-yet-evaluated; insufficient evidence is a first-class unknown. Accepted evidence and body-free quarantine/provider provenance may be read, while rejected provider text remains absent. Coverage reads never mutate canon, the accepted head, external state, or Avatar participation.",
        "cardRouting": "A verified provider may nominate zero to three Cards from exact source evidence. The trusted router accounts for all 160 Cards and enforces typed gates; deterministic mode never substitutes word overlap.",
        "semanticDistillation": "A current verified provider may propose evidence-constrained semantic candidates from one stable hierarchy unit. Trusted code stamps offsets and digests; every candidate remains outside canon until a separate authority promotes it.",
        "semanticReview": "Human accept, reject, correct, merge, split, and supersede decisions span immutable Story Object, relationship, semantic-distillation, and Card-answer candidate revisions. Derived candidates inherit exact source/version/digest bindings and remain non-canon; replay and recovery never mutate source candidates, Story Objects, Card answers, canon, or the accepted manuscript head.",
        "semanticQuality": "The gate evaluates caller-supplied synthetic public semantic extraction suites and publishes one digest-pinned repository self-check. A passing reference certifies only deterministic harness replay; it never certifies the selected provider, active model, a manuscript, or Avatar participation.",
        "causalityGraphs": "Typed causal nodes and edges are candidate analysis over sealed semantic or explicit inputs. Every link remains evidence-, manuscript-, hierarchy-, and story-object-bound; weak and-then adjacency is never promoted to causation. Append, replay, and recovery never mutate canon, the accepted manuscript head, source prose, or Avatar participation.",
        "temporalModels": "Story chronology and manuscript/discourse order remain separate sealed projections. Character and world overlays use exact Story Object IDs; conflict tickets are inspectable candidate-analysis records. Reads and replay never resolve tickets, mutate canon, move the accepted manuscript head, expose raw prose, or claim human or Avatar judgment.",
        "narrativeThreads": "Promise, question, and M.I.C.E. states are evidence-bound interpretations with explicit human or provider provenance. Dormancy, false-promise, and scale alerts are deterministic consequences of recorded metadata, not literary judgments. Studio reads and replay never alter source, Story state, canon, or the accepted manuscript head.",
        "knowledgeStates": "Narrator, focalizer, character, and reader access remain separate attributed projections at an exact temporal point. Empty cells mean no recorded state. POV gaps are evidence-backed attention candidates rather than literary defects; explicit withholding remains protected. Reads and replay never infer empathy, detect lies, mutate canon, or move the accepted manuscript head.",
        "diagnosticHeatmaps": "Pacing and text-complexity cells are labeled source-derived proxies; attention and emotion retain exact reader-effect truth classes; voice uses only human-confirmed dialogue attribution; continuity shows zero only inside exact model coverage. Genre ranges are navigation aids, not research standards or quality targets. Reads never infer hidden reader state, literary quality, canon, or acceptance.",
        "agentTelemetry": "Read-only project aggregates expose sealed provider/model identities, elapsed-time availability, Experience-recorded cost-to-gain, calibration, regression, and explicit runtime slow/degraded/offline states. Prompt bodies, source prose, provider responses, credentials, absolute custody paths, and inferred token counts remain absent. Hapa Wisdom Studio owns its record projection; Hapa Telemetry Node is an optional ecosystem subscriber, never a runtime dependency.",
        "stackParity": "Python core, loopback API, JSON CLI, browser UI, SQLite, macOS desktop lifecycle, tests, the optional oMLX adapter, the bounded in-app documentation viewer, and the canonical structured smoke receipt are shipped applicable surfaces. Unity is absent and non-applicable.",
        "publicDocs": "Authenticated, same-origin reads expose only an explicit packaged allowlist of repository documentation. Callers cannot submit paths, render document HTML, reach private custody, obtain credentials or absolute filesystem locations, or gain mutation authority.",
        "formatAdapters": "The explicit local CLI reads bounded operator-owned TXT, Markdown, DOCX, EPUB, Fountain, FDX, and Scrivener sources, normalizes them to Markdown, records source digests and unsupported constructs, and never rewrites the source. Browser/API ingest remains content-only and path-blind.",
        "mediaHandoffs": "Image, audio, and video requests route only to registered existing owner contracts and carry digest-bound Scene, source, Card, style, identity/consent, timeline, canon-snapshot, prompt-reference, and parameters provenance. Owner health is reachability evidence only; fixture or stub output is never model-generation proof. Receipts, partial progress, cancellation request, owner acknowledgement, and rollback are append-only facts. Every returned asset remains draft-only until a separate owning workflow explicitly promotes it; no handoff mutates source, Story state, canon, or the accepted head.",
        "agentRegistry": "Registry identity and advertised capabilities are discovery evidence only. Resolution makes an actor eligible; it does not prove execution or grant mutation authority.",
        "avatarExecutor": "One Registry identity and logical role must bind explicitly to one dedicated, hardened Hermes profile endpoint. Participation is verified only after the remote run completes and its output passes the sealed provider contract.",
        "agentRequired": "Literary judgment, prose generation, and blind reader evaluation require a human or connected Avatar/model.",
        "humanAuthority": "Only explicit operator decisions accept/reject revisions or amend project constitutions.",
    },
    "auth": {
        "health": "public",
        "capabilitiesAndV1": "bearer-or-same-origin-session",
        "browserMutation": "exact-origin-plus-session-bound-csrf",
        "bearerCredentials": "authorization-header-only",
        "bind": "loopback-default-tls-required-non-loopback",
    },
    "httpSecurity": {
        "rateLimits": "bounded-per-client-ip-and-route-class",
        "requestBodies": "route-bounded-content-length-no-transfer-encoding",
        "requestTimeout": "bounded-header-and-body-read",
        "secretPublication": "never-url-referrer-public-error-status-or-log",
    },
    "avatarRoleDefaults": DEFAULT_ROSTER,
}


def readiness_document(
    provider_registry: ProviderRegistry | None = None,
    agent_registry: AgentRegistryClient | None = None,
    avatar_executor_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    readiness = provider_registry.readiness() if provider_registry else current_readiness()
    readiness["operations"]["modeOrchestration"] = mode_orchestration_readiness(readiness)
    if agent_registry is not None:
        registry = agent_registry.document()
        readiness["agentRegistry"] = registry
        readiness["operations"]["avatarParticipation"]["identityDiscovery"] = registry["status"]
        avatar = readiness["operations"]["avatarParticipation"]
        avatar["available"] = bool(avatar_executor_status and avatar_executor_status.get("available"))
        avatar["state"] = (
            avatar_executor_status.get("state", "unavailable")
            if avatar_executor_status else "unavailable"
        )
        avatar["executor"] = avatar_executor_status or {
            "schemaVersion": "hapa.avatar-executor-status.v1",
            "state": "unavailable",
            "available": False,
            "bindingCount": 0,
            "readyBindingCount": 0,
            "fallbackPolicy": "explicit-only",
        }
        avatar["requires"] = [
            "resolved-agent-registry-identity",
            "explicit-hardened-hermes-profile-binding",
            "current-hermes-lifecycle-probe",
            "sealed-provider-output",
        ]
    return readiness


def runtime_settings_document(
    provider_registry: ProviderRegistry | None = None,
) -> dict[str, Any]:
    """Publish bounded runtime behavior without exposing credential state."""
    registry = provider_registry or ProviderRegistry()
    return {
        "schemaVersion": "hapa.wisdom-studio.runtime-settings.v1",
        "storyboardTimeoutSeconds": registry.storyboard_timeout,
        "storyboardTimeoutEnvironment": (
            "HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS"
        ),
        "credentialValue": False,
    }


def _rewrite_variant_store(
    db: Database,
    provider_registry: ProviderRegistry,
) -> RewriteVariantStore:
    artifacts = ContentArtifactStore(db)
    branches = BranchDiffStore(db, artifacts)
    writer = WriterGenerationStore(
        db,
        provider_registry,
        artifact_store=artifacts,
        branch_store=branches,
        preview_store=PatchPreviewStore(db, branches),
    )
    return RewriteVariantStore(
        db,
        writer,
        artifact_store=artifacts,
        branch_store=branches,
    )


def _partial_merge_acceptance_store(
    db: Database,
    provider_registry: ProviderRegistry,
) -> PartialMergeAcceptanceStore:
    rewrites = _rewrite_variant_store(db, provider_registry)
    branches = rewrites.branches
    previews = rewrites.writer.previews
    partial_merges = PartialMergeStore(db, branches, previews)
    sentinels = ContinuitySentinelStore(
        db,
        rewrites.artifacts,
        branches,
        previews,
    )
    return PartialMergeAcceptanceStore(
        db,
        partial_merges,
        rewrites,
        sentinels,
        RewriteReviewService(
            rewrites,
            sentinels,
            preview_store=previews,
            branch_store=branches,
            writer_store=rewrites.writer,
            authority_store=branches.tool_authority,
        ),
    )


def capabilities_document(
    provider_registry: ProviderRegistry | None = None,
    agent_registry: AgentRegistryClient | None = None,
    avatar_executor_status: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        **CAPABILITIES,
        "readiness": readiness_document(
            provider_registry,
            agent_registry,
            avatar_executor_status,
        ),
        "runtimeSettings": runtime_settings_document(provider_registry),
    }


def default_token_path() -> Path:
    configured = os.environ.get("HAPA_WISDOM_STUDIO_TOKEN_FILE")
    return Path(configured).expanduser() if configured else Path.home() / ".hapa-wisdom-studio" / "node.token"


def ensure_token(path: Path | None = None) -> str:
    env_token = os.environ.get("HAPA_WISDOM_STUDIO_TOKEN")
    if env_token:
        return env_token
    token_path = path or default_token_path()
    token_path.parent.mkdir(parents=True, exist_ok=True)
    if token_path.exists():
        return token_path.read_text(encoding="utf-8").strip()
    token = secrets.token_urlsafe(36)
    token_path.write_text(token + "\n", encoding="utf-8")
    token_path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    return token


SESSION_COOKIE_NAME = "hapa_wisdom_session"
CSRF_COOKIE_NAME = "hapa_wisdom_csrf"
CSRF_HEADER_NAME = "X-Hapa-CSRF"
URL_CREDENTIAL_FIELDS = frozenset(
    {
        "access_token",
        "api_key",
        "apikey",
        "authorization",
        "bearer",
        "credential",
        "password",
        "secret",
        "token",
    }
)
DEFAULT_BODY_LIMIT = 1024 * 1024
LARGE_BODY_LIMIT = 16 * 1024 * 1024
CANONICAL_CARD_CATALOG_ID = "hapa-wisdom-card-catalog"
DEFAULT_CANONICAL_CARD_CATALOG = (
    Path.home() / "Desktop" / "boba-tea-strum-set" / "hapa_card_catalog.csv"
)
DEFAULT_RATE_LIMITS: dict[str, tuple[int, int]] = {
    "global": (1200, 60),
    "public-read": (240, 60),
    "session": (30, 60),
    "static": (600, 60),
    "authenticated-read": (600, 60),
    "mutation": (180, 60),
    "expensive-mutation": (30, 60),
    "auth-failure": (30, 60),
}


class RequestSecurityError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": self.message}


def _validated_canonical_catalog_path(value: str | Path) -> Path:
    """Resolve one operator-owned regular file without accepting symlink custody."""

    candidate = Path(value).expanduser()
    if not candidate.is_absolute() or ".." in candidate.parts:
        raise ValueError("canonical Card catalog must be one absolute regular non-symlink file")
    current = Path(candidate.anchor)
    try:
        for part in candidate.parts[1:]:
            current /= part
            if current.is_symlink():
                raise ValueError("canonical Card catalog must not traverse symlinks")
        metadata = candidate.lstat()
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("canonical Card catalog must be one regular file")
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise ValueError("canonical Card catalog is unavailable") from error
    if resolved != candidate:
        raise ValueError("canonical Card catalog must not traverse symlinks")
    return resolved


@dataclass(frozen=True)
class ServerSecurityConfiguration:
    loopback: bool
    public_origin: str
    secure_cookies: bool
    tls_certificate: Path | None = None
    tls_key: Path | None = None


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    limit: int
    remaining: int
    reset_after: int


class InMemoryRateLimiter:
    """Bounded, process-local fixed-window limits keyed by client IP and route class."""

    def __init__(
        self,
        policies: dict[str, tuple[int, int]] | None = None,
        *,
        clock: Any = time.monotonic,
    ) -> None:
        self.policies = dict(DEFAULT_RATE_LIMITS)
        if policies:
            for scope, policy in policies.items():
                limit, window = policy
                if not isinstance(limit, int) or not isinstance(window, int) or limit < 1 or window < 1:
                    raise ValueError("rate-limit policies require positive integer limit/window pairs")
                self.policies[scope] = (limit, window)
        self.clock = clock
        self._lock = threading.Lock()
        self._events: dict[tuple[str, str], collections.deque[float]] = {}

    def consume(self, client_ip: str, scope: str) -> RateLimitDecision:
        limit, window = self.policies.get(scope, self.policies["global"])
        now = float(self.clock())
        key = (client_ip, scope)
        with self._lock:
            events = self._events.setdefault(key, collections.deque())
            cutoff = now - window
            while events and events[0] <= cutoff:
                events.popleft()
            if len(events) >= limit:
                reset = max(1, int(window - (now - events[0]) + 0.999))
                return RateLimitDecision(False, limit, 0, reset)
            events.append(now)
            remaining = max(0, limit - len(events))
            if len(self._events) > 10000:
                stale = [item for item, bucket in self._events.items() if not bucket or bucket[-1] <= cutoff]
                for item in stale[:2000]:
                    self._events.pop(item, None)
            return RateLimitDecision(True, limit, remaining, window)


def _is_loopback_host(host: str) -> bool:
    normalized = host.strip().strip("[]").lower()
    if normalized == "localhost":
        return True
    try:
        return ipaddress.ip_address(normalized).is_loopback
    except ValueError:
        return False


def _canonical_origin(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
        port = parsed.port
    except ValueError as error:
        raise ValueError("origin is malformed") from error
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("origin must be one credential-free HTTP(S) origin")
    host = parsed.hostname.rstrip(".").lower()
    if ":" in host:
        host = f"[{host}]"
    default_port = 443 if parsed.scheme == "https" else 80
    authority = host if port in {None, default_port} else f"{host}:{port}"
    return f"{parsed.scheme}://{authority}"


def server_security_configuration(
    host: str,
    port: int,
    token: str,
    environ: dict[str, str] | None = None,
) -> ServerSecurityConfiguration:
    environment = os.environ if environ is None else environ
    if _is_loopback_host(host):
        shown_host = "[::1]" if host.strip("[]") == "::1" else host
        return ServerSecurityConfiguration(
            loopback=True,
            public_origin=f"http://{shown_host}:{port}",
            secure_cookies=False,
        )
    if environment.get("HAPA_WISDOM_STUDIO_ALLOW_NON_LOOPBACK") != "1":
        raise ValueError("non-loopback binding requires explicit secure configuration")
    if len(token.encode("utf-8")) < 32:
        raise ValueError("non-loopback binding requires a strong server token")
    origin_value = environment.get("HAPA_WISDOM_STUDIO_PUBLIC_ORIGIN", "")
    try:
        public_origin = _canonical_origin(origin_value)
    except ValueError as error:
        raise ValueError("non-loopback binding requires one valid HTTPS public origin") from error
    parsed_origin = urllib.parse.urlsplit(public_origin)
    origin_port = parsed_origin.port or 443
    if parsed_origin.scheme != "https" or origin_port != port:
        raise ValueError("non-loopback binding requires an HTTPS public origin on the bound port")
    cert_value = environment.get("HAPA_WISDOM_STUDIO_TLS_CERT_FILE", "")
    key_value = environment.get("HAPA_WISDOM_STUDIO_TLS_KEY_FILE", "")
    certificate = Path(cert_value).expanduser() if cert_value else None
    key = Path(key_value).expanduser() if key_value else None
    if not certificate or not key or not certificate.is_file() or not key.is_file():
        raise ValueError("non-loopback binding requires available TLS certificate and key files")
    return ServerSecurityConfiguration(
        loopback=False,
        public_origin=public_origin,
        secure_cookies=True,
        tls_certificate=certificate,
        tls_key=key,
    )


def _bounded_timeout(value: float | str | None, default: float = 15.0) -> float:
    try:
        parsed = float(value) if value is not None else default
    except (TypeError, ValueError):
        return default
    return min(120.0, max(0.1, parsed))


def content_artifact_read_document(
    store: ContentArtifactStore,
    project_id: str,
    reference_id: str,
    representation: str = "text",
) -> dict[str, Any]:
    """Return content only through an explicit, integrity-verified read."""

    if representation not in {"text", "base64"}:
        raise ArtifactStoreError(
            "artifact_store_input_invalid",
            "representation must be text or base64",
        )
    reference = store.get_reference(project_id, reference_id)
    if reference is None:
        raise ArtifactStoreOwnershipError()
    if representation == "text":
        content = store.read_text(project_id, reference_id)
    else:
        content = base64.b64encode(store.read_bytes(project_id, reference_id)).decode("ascii")
    return {
        "schemaVersion": "hapa.content-artifact-read.v1",
        "projectId": project_id,
        "referenceId": reference_id,
        "recordDigest": reference["recordDigest"],
        "artifactDigest": reference["artifact"]["digest"],
        "byteCount": reference["artifact"]["byteCount"],
        "mediaType": reference["classification"]["mediaType"],
        "encoding": reference["classification"]["encoding"],
        "representation": representation,
        "content": content,
        "verified": True,
        "writePerformed": False,
    }


def inline_content_artifact_bundle(
    store: ContentArtifactStore,
    project_id: str,
) -> dict[str, Any]:
    """Create an explicit path-free API export of a verified portable bundle."""

    with tempfile.TemporaryDirectory(prefix="hapa-artifact-export-") as directory:
        path = Path(directory) / "project-artifacts.hapa.zip"
        exported = store.export_bundle(project_id, path)
        bundle = base64.b64encode(path.read_bytes()).decode("ascii")
    return {
        "schemaVersion": "hapa.content-artifact-inline-bundle.v1",
        "projectId": project_id,
        "manifestDigest": exported["manifestDigest"],
        "referenceCount": exported["referenceCount"],
        "blobCount": exported["blobCount"],
        "byteCount": exported["byteCount"],
        "representation": "base64",
        "bundleBase64": bundle,
        "verified": True,
    }


def inline_project_bundle(database_path: str | Path, project_id: str, scope: str) -> dict[str, Any]:
    """Create a verified, path-free project bundle for authenticated download."""

    if scope not in {"private", "public"}:
        raise ProjectBundleError("project_bundle_scope_invalid", "scope must be private or public")
    with tempfile.TemporaryDirectory(prefix="hapa-project-export-") as directory:
        suffix = "private" if scope == "private" else "public"
        path = Path(directory) / f"{project_id}.{suffix}.hapa.zip"
        exported = ProjectBundle(database_path).create(project_id, path, scope=scope)
        bundle = base64.b64encode(path.read_bytes()).decode("ascii")
    return {
        "schemaVersion": "hapa.wisdom-studio.inline-project-bundle.v1",
        "projectId": project_id,
        "scope": scope,
        "fileName": f"{project_id}.{suffix}.hapa.zip",
        "manifest": exported["manifest"],
        "archiveDigest": exported["archiveDigest"],
        "byteCount": exported["byteCount"],
        "representation": "base64",
        "bundleBase64": bundle,
        "verified": True,
        "qualityMeasured": False,
    }


def decode_content_artifact_base64(value: Any, label: str) -> bytes:
    if not isinstance(value, str) or not value:
        raise ArtifactStoreError(
            "artifact_store_input_invalid",
            f"{label} must be non-empty base64 text",
        )
    try:
        return base64.b64decode(value.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError) as error:
        raise ArtifactStoreError(
            "artifact_store_input_invalid",
            f"{label} must be canonical base64 text",
        ) from error


REVISION_HUMAN_ACTOR = "human:authenticated-operator"
_REVISION_RECORD_TABLES = {
    "branch": "revision_branches",
    "diff": "revision_branch_diffs",
    "rollback": "revision_rollback_proposals",
    "decision": "revision_head_decisions",
}


def assert_revision_record_project(
    db: Database,
    record_type: str,
    record_id: str,
    project_id: str,
) -> None:
    """Fail as a project-scoped 404 when an opaque revision ID belongs elsewhere."""

    table = _REVISION_RECORD_TABLES[record_type]
    row = db.one(f"SELECT project_id FROM {table} WHERE id=?", (record_id,))
    if row is not None and row["project_id"] != project_id:
        raise BranchDiffError(
            f"branch_diff_{record_type}_unknown",
            f"{record_type} does not belong to the project",
            status=404,
        )


def revision_head_document(
    db: Database,
    project_id: str,
    store: BranchDiffStore | None = None,
) -> dict[str, Any]:
    """Return a verified accepted-head projection without returning manuscript text."""

    row = db.one(
        """SELECT p.id AS project_id,p.current_manuscript_version_id AS version_id,
                  m.parent_version_id,m.content_digest,m.content,m.word_count,
                  m.branch_name,m.accepted,m.created_by,m.created_at
           FROM projects p LEFT JOIN manuscript_versions m
             ON m.id=p.current_manuscript_version_id
           WHERE p.id=?""",
        (project_id,),
    )
    if row is None:
        raise BranchDiffError(
            "branch_diff_project_unknown",
            "project does not exist",
            status=404,
        )
    if not row["version_id"] or row["content"] is None or not row["content_digest"]:
        raise BranchDiffError(
            "branch_diff_accepted_head_missing",
            "project has no accepted manuscript head",
        )
    if not bool(row["accepted"]) or digest_text(str(row["content"])) != row["content_digest"]:
        raise BranchDiffError(
            "branch_diff_store_tampered",
            "accepted manuscript head does not replay to its sealed digest",
        )
    tail = db.one(
        """SELECT id,sequence,record_digest FROM revision_head_decisions
           WHERE project_id=? ORDER BY sequence DESC LIMIT 1""",
        (project_id,),
    )
    if tail is not None:
        tail_document = (store or BranchDiffStore(
            db,
            ContentArtifactStore(db),
        )).get_decision(project_id, tail["id"])
        if (
            tail_document is None
            or tail_document["sequence"] != tail["sequence"]
            or tail_document["recordDigest"] != tail["record_digest"]
        ):
            raise BranchDiffError(
                "branch_diff_store_tampered",
                "accepted-head decision tail does not replay",
            )
    return {
        "schemaVersion": "hapa.revision-head.v1",
        "projectId": project_id,
        "acceptedHead": {
            "manuscriptVersionId": row["version_id"],
            "manuscriptDigest": row["content_digest"],
            "parentManuscriptVersionId": row["parent_version_id"],
            "branchName": row["branch_name"],
            "wordCount": row["word_count"],
            "accepted": True,
            "createdBy": row["created_by"],
            "createdAt": row["created_at"],
        },
        "decisionTail": (
            {
                "decisionId": tail["id"],
                "decisionDigest": tail["record_digest"],
                "sequence": tail["sequence"],
            }
            if tail is not None
            else None
        ),
        "authority": {
            "decisionActor": REVISION_HUMAN_ACTOR,
            "requestActorOverrideAllowed": False,
            "legacyProposalApplyUsed": False,
        },
        "contentInline": False,
        "verified": True,
        "writePerformed": False,
    }


def revision_head_history(
    store: BranchDiffStore,
    project_id: str,
    *,
    after_sequence: int = 0,
    limit: int = 500,
) -> dict[str, Any]:
    if (
        isinstance(after_sequence, bool)
        or not isinstance(after_sequence, int)
        or after_sequence < 0
        or isinstance(limit, bool)
        or not isinstance(limit, int)
        or limit < 1
        or limit > 1000
    ):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            "head history requires afterSequence >= 0 and limit from 1 to 1000",
            status=400,
        )
    if store.db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
        raise BranchDiffError(
            "branch_diff_project_unknown",
            "project does not exist",
            status=404,
        )
    rows = store.db.all(
        """SELECT id FROM revision_head_decisions
           WHERE project_id=? AND sequence>? ORDER BY sequence LIMIT ?""",
        (project_id, after_sequence, limit),
    )
    items = [store.get_decision(project_id, row["id"]) for row in rows]
    return {
        "schemaVersion": "hapa.revision-head-history.v1",
        "projectId": project_id,
        "afterSequence": after_sequence,
        "limit": limit,
        "items": items,
        "count": len(items),
        "contentInline": False,
        "writePerformed": False,
    }


def decide_revision_head(
    store: BranchDiffStore,
    project_id: str,
    decision_id: str,
    proposal_type: str,
    proposal_id: str,
    decision: str,
    *,
    expected_head_version_id: str,
    expected_head_digest: str,
    expected_decision_id: str | None,
    expected_decision_digest: str | None,
    rationale: str,
    actor_id: str = REVISION_HUMAN_ACTOR,
) -> dict[str, Any]:
    """Bind a human decision to both the accepted head and decision-chain tail."""

    if (expected_decision_id is None) != (expected_decision_digest is None):
        raise BranchDiffError(
            "branch_diff_input_invalid",
            "expectedDecisionId and expectedDecisionDigest must both be null or both be supplied",
            status=400,
        )
    if expected_decision_id is not None:
        if not isinstance(expected_decision_id, str) or not expected_decision_id:
            raise BranchDiffError(
                "branch_diff_input_invalid",
                "expectedDecisionId must be a non-empty identifier",
                status=400,
            )
        if (
            not isinstance(expected_decision_digest, str)
            or len(expected_decision_digest) != 64
            or any(character not in "0123456789abcdef" for character in expected_decision_digest)
        ):
            raise BranchDiffError(
                "branch_diff_input_invalid",
                "expectedDecisionDigest must be a lowercase SHA-256 digest",
                status=400,
            )
    assert_revision_record_project(store.db, "decision", decision_id, project_id)
    existing = store.get_decision(project_id, decision_id)
    if existing is not None:
        actual_id = existing["previousDecisionId"]
        actual_digest = existing["previousDecisionDigest"]
    else:
        tail = store.db.one(
            """SELECT id,record_digest FROM revision_head_decisions
               WHERE project_id=? ORDER BY sequence DESC LIMIT 1""",
            (project_id,),
        )
        if tail is None:
            actual_id = None
            actual_digest = None
        else:
            tail_document = store.get_decision(project_id, tail["id"])
            if tail_document is None:
                raise BranchDiffError(
                    "branch_diff_store_tampered",
                    "accepted-head decision tail is missing",
                )
            actual_id = tail_document["decisionId"]
            actual_digest = tail_document["recordDigest"]
    if actual_id != expected_decision_id or actual_digest != expected_decision_digest:
        raise BranchDiffError(
            "branch_diff_decision_tail_stale",
            "accepted-head decision tail changed",
        )
    return store.decide_head(
        project_id,
        decision_id,
        proposal_type,
        proposal_id,
        decision,
        expected_head_version_id=expected_head_version_id,
        expected_head_digest=expected_head_digest,
        rationale=rationale,
        actor_id=actor_id,
    )


class WisdomHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        address: tuple[str, int],
        db_path: str | Path | None = None,
        token: str | None = None,
        provider_registry: ProviderRegistry | None = None,
        agent_registry: AgentRegistryClient | None = None,
        *,
        security_config: ServerSecurityConfiguration | None = None,
        rate_limits: dict[str, tuple[int, int]] | None = None,
        body_limits: dict[str, int] | None = None,
        request_timeout_seconds: float | None = None,
        canonical_catalog_path: str | Path | None = None,
    ):
        effective_token = token or ensure_token()
        configured_catalog = canonical_catalog_path
        if configured_catalog is None:
            configured_catalog = os.environ.get("HAPA_WISDOM_STUDIO_CATALOG_PATH")
        if configured_catalog is None and DEFAULT_CANONICAL_CARD_CATALOG.is_file():
            configured_catalog = DEFAULT_CANONICAL_CARD_CATALOG
        validated_catalog = (
            _validated_canonical_catalog_path(configured_catalog)
            if configured_catalog is not None
            else None
        )
        if not _is_loopback_host(address[0]):
            if security_config is None:
                security_config = server_security_configuration(
                    address[0],
                    address[1],
                    effective_token,
                )
            try:
                configured_origin = _canonical_origin(security_config.public_origin)
                origin = urllib.parse.urlsplit(configured_origin)
                origin_port = origin.port or 443
            except ValueError as error:
                raise ValueError("non-loopback server requires a valid secure configuration") from error
            if (
                security_config.loopback
                or not security_config.secure_cookies
                or len(effective_token.encode("utf-8")) < 32
                or origin.scheme != "https"
                or origin_port != address[1]
                or security_config.tls_certificate is None
                or security_config.tls_key is None
                or not security_config.tls_certificate.is_file()
                or not security_config.tls_key.is_file()
            ):
                raise ValueError("non-loopback server requires a valid secure configuration")
        super().__init__(address, WisdomHandler)
        self.db_path = db_path
        self.token = effective_token
        self.security_config = security_config or server_security_configuration(
            address[0],
            self.server_address[1],
            effective_token,
        )
        port = self.server_address[1]
        if self.security_config.loopback:
            self.public_origins = {
                f"http://127.0.0.1:{port}",
                f"http://localhost:{port}",
                f"http://[::1]:{port}",
            }
        else:
            self.public_origins = {self.security_config.public_origin}
        self.allowed_authorities = {
            urllib.parse.urlsplit(origin).netloc.lower()
            for origin in self.public_origins
        }
        self.request_timeout_seconds = _bounded_timeout(
            request_timeout_seconds
            if request_timeout_seconds is not None
            else os.environ.get("HAPA_WISDOM_STUDIO_REQUEST_TIMEOUT_SECONDS")
        )
        self.rate_limiter = InMemoryRateLimiter(rate_limits)
        self.body_limits = {
            "default": DEFAULT_BODY_LIMIT,
            "large": LARGE_BODY_LIMIT,
            **(body_limits or {}),
        }
        self.sensitive_values = {
            value
            for key, value in os.environ.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "PASSWORD"))
            and len(value) >= 4
        }
        self.sensitive_values.add(self.token)
        self.provider_registry = provider_registry or ProviderRegistry()
        self.agent_registry = agent_registry or AgentRegistryClient()
        self.canonical_catalog_path = validated_catalog
        self._ai_job_runtime_lock = threading.Lock()
        self._ai_job_runtime: AIJobRuntime | None = None
        effective_db_path = Path(self.db_path or default_db_path()).expanduser()
        if effective_db_path.exists():
            # Existing Studios recover interrupted jobs at server startup. A
            # brand-new server stays storage-free until a database-backed
            # surface is actually used, preserving the read-only Registry
            # planes' zero-SQLite contract.
            self._ai_job_runtime = AIJobRuntime(
                self.db_path, self.provider_registry
            )
        self.revision_decision_lock = threading.Lock()
        configured_web_root = os.environ.get("HAPA_WISDOM_STUDIO_WEB_ROOT")
        self.web_root = Path(configured_web_root).expanduser().resolve() if configured_web_root else Path(__file__).resolve().parent.parent / "web"

    @property
    def ai_job_runtime(self) -> AIJobRuntime:
        runtime = self._ai_job_runtime
        if runtime is not None:
            return runtime
        with self._ai_job_runtime_lock:
            if self._ai_job_runtime is None:
                self._ai_job_runtime = AIJobRuntime(
                    self.db_path, self.provider_registry
                )
            return self._ai_job_runtime

    def canonical_catalog(self, catalog_id: Any) -> Path:
        if catalog_id != CANONICAL_CARD_CATALOG_ID:
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "catalog_identity_invalid",
                "Card import requires the exact configured catalog identity",
            )
        if self.canonical_catalog_path is None:
            raise RequestSecurityError(
                HTTPStatus.CONFLICT,
                "catalog_unavailable",
                "The configured Card catalog is unavailable",
            )
        try:
            current = _validated_canonical_catalog_path(self.canonical_catalog_path)
        except ValueError as error:
            raise RequestSecurityError(
                HTTPStatus.CONFLICT,
                "catalog_custody_invalid",
                "The configured Card catalog no longer has valid file custody",
            ) from error
        if current != self.canonical_catalog_path:
            raise RequestSecurityError(
                HTTPStatus.CONFLICT,
                "catalog_custody_invalid",
                "The configured Card catalog no longer has valid file custody",
            )
        return current

    def get_request(self) -> tuple[socket.socket, Any]:
        request, client_address = super().get_request()
        request.settimeout(self.request_timeout_seconds)
        return request, client_address


class WisdomHandler(BaseHTTPRequestHandler):
    server: WisdomHTTPServer
    SESSION_MAX_AGE = 7 * 24 * 60 * 60
    server_version = "HapaWisdomStudio"
    sys_version = ""

    def _expire_header_read(self) -> None:
        self._header_deadline_expired.set()
        try:
            self.connection.shutdown(socket.SHUT_RD)
        except OSError:
            pass

    def handle_one_request(self) -> None:
        self._header_deadline_expired = threading.Event()
        self._header_deadline_timer = threading.Timer(
            self.server.request_timeout_seconds,
            self._expire_header_read,
        )
        self._header_deadline_timer.daemon = True
        self._header_deadline_timer.start()
        try:
            super().handle_one_request()
        finally:
            self._header_deadline_timer.cancel()

    def parse_request(self) -> bool:
        parsed = super().parse_request()
        self._header_deadline_timer.cancel()
        if self._header_deadline_expired.is_set():
            self.close_connection = True
            self._json(
                HTTPStatus.REQUEST_TIMEOUT,
                {
                    "ok": False,
                    "code": "request_header_timeout",
                    "error": "request headers were not received within the bounded timeout",
                },
                headers={"Connection": "close"},
            )
            return False
        return parsed

    def _redact_sensitive_text(self, value: str) -> str:
        redacted = value
        for secret in self.server.sensitive_values:
            if secret:
                redacted = redacted.replace(secret, "[REDACTED]")
        redacted = re.sub(
            r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+",
            "Bearer [REDACTED]",
            redacted,
        )
        redacted = re.sub(
            r"(?i)([?&](?:access_?token|api_?key|apikey|authorization|bearer|credential|password|secret|token)=)[^&#\s]*",
            r"\1[REDACTED]",
            redacted,
        )
        return redacted

    def _redact_payload(self, value: Any) -> Any:
        if isinstance(value, str):
            return self._redact_sensitive_text(value)
        if isinstance(value, list):
            return [self._redact_payload(item) for item in value]
        if isinstance(value, tuple):
            return [self._redact_payload(item) for item in value]
        if isinstance(value, dict):
            return {str(key): self._redact_payload(item) for key, item in value.items()}
        return value

    def log_message(self, format: str, *args: object) -> None:
        if os.environ.get("HAPA_WISDOM_STUDIO_QUIET") == "1":
            return
        try:
            message = format % args
        except (TypeError, ValueError):
            message = format
        safe = self._redact_sensitive_text(message.replace("\r", " ").replace("\n", " "))
        sys.stderr.write(f"{self.address_string()} - {safe}\n")

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        if os.environ.get("HAPA_WISDOM_STUDIO_QUIET") == "1":
            return
        try:
            path = urllib.parse.urlsplit(self.path).path or "/"
        except ValueError:
            path = "/invalid-request-target"
        self.log_message('"%s %s" %s %s', self.command, path, code, size)

    def _security_headers(self, *, html: bool = False) -> dict[str, str]:
        csp = (
            "default-src 'self'; base-uri 'none'; form-action 'self'; "
            "frame-ancestors 'none'; object-src 'none'; style-src 'self'; "
            "script-src 'self'; img-src 'self' data:; connect-src 'self'"
            if html
            else "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
        )
        headers = {
            "Cache-Control": "no-store",
            "Content-Security-Policy": csp,
            "Cross-Origin-Opener-Policy": "same-origin",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
            "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "X-Permitted-Cross-Domain-Policies": "none",
        }
        if self.server.security_config.secure_cookies:
            headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return headers

    def _send_standard_headers(self, *, html: bool = False) -> None:
        for key, value in self._security_headers(html=html).items():
            self.send_header(key, value)
        for key, value in getattr(self, "_rate_headers", {}).items():
            self.send_header(key, value)

    @staticmethod
    def _iter_headers(
        headers: dict[str, str] | list[tuple[str, str]] | tuple[tuple[str, str], ...] | None,
    ) -> list[tuple[str, str]]:
        if headers is None:
            return []
        return list(headers.items()) if isinstance(headers, dict) else list(headers)

    def _json(
        self,
        status: int,
        payload: Any,
        headers: dict[str, str] | list[tuple[str, str]] | tuple[tuple[str, str], ...] | None = None,
    ) -> None:
        body = json.dumps(self._redact_payload(payload), ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_standard_headers()
        for key, value in self._iter_headers(headers):
            self.send_header(key, self._redact_sensitive_text(value))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(
        self,
        code: int,
        message: str | None = None,
        explain: str | None = None,
    ) -> None:
        safe_message = HTTPStatus(code).phrase if code in HTTPStatus._value2member_map_ else "request failed"
        self._json(code, {"ok": False, "code": "http_error", "error": safe_message})

    def _sse(self, events: list[dict[str, Any]]) -> None:
        body = "".join(
            f"id: {event['sequence']}\nevent: {event['eventType']}\ndata: {json.dumps(event, ensure_ascii=False, separators=(',', ':'))}\n\n"
            for event in self._redact_payload(events)
        ).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Content-Length", str(len(body)))
        self._send_standard_headers()
        self.end_headers()
        self.wfile.write(body)

    def _body_limit(self, path: str) -> int:
        large = (
            path.endswith("/ingest")
            or "/content-artifacts" in path
            or path == "/v1/quality/semantic-extraction/evaluate"
        )
        return int(self.server.body_limits["large" if large else "default"])

    def _read_json(self, limit: int | None = None) -> dict[str, Any]:
        if self.headers.get("Transfer-Encoding"):
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "transfer_encoding_forbidden",
                "chunked or transformed request bodies are not accepted",
            )
        raw_length = self.headers.get("Content-Length", "0") or "0"
        try:
            length = int(raw_length)
        except ValueError as error:
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "content_length_invalid",
                "Content-Length must be one non-negative integer",
            ) from error
        if length < 0:
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "content_length_invalid",
                "Content-Length must be one non-negative integer",
            )
        effective_limit = limit if limit is not None else self._body_limit(urllib.parse.urlsplit(self.path).path)
        if length > effective_limit:
            raise RequestSecurityError(
                HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                "request_body_too_large",
                "request body exceeds the bounded route limit",
                headers={"Connection": "close"},
            )
        if length == 0:
            return {}
        content_type = self.headers.get("Content-Type", "")
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            raise RequestSecurityError(
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
                "content_type_invalid",
                "Content-Type must be application/json",
            )
        body_deadline_expired = threading.Event()

        def expire_body_read() -> None:
            body_deadline_expired.set()
            try:
                self.connection.shutdown(socket.SHUT_RD)
            except OSError:
                pass

        deadline = threading.Timer(self.server.request_timeout_seconds, expire_body_read)
        deadline.daemon = True
        deadline.start()
        try:
            self.connection.settimeout(self.server.request_timeout_seconds)
            encoded = self.rfile.read(length)
        except (TimeoutError, socket.timeout) as error:
            raise RequestSecurityError(
                HTTPStatus.REQUEST_TIMEOUT,
                "request_body_timeout",
                "request body was not received within the bounded timeout",
                headers={"Connection": "close"},
            ) from error
        finally:
            deadline.cancel()
            self.connection.settimeout(self.server.request_timeout_seconds)
        if body_deadline_expired.is_set():
            raise RequestSecurityError(
                HTTPStatus.REQUEST_TIMEOUT,
                "request_body_timeout",
                "request body was not received within the bounded timeout",
                headers={"Connection": "close"},
            )
        if len(encoded) != length:
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "request_body_incomplete",
                "request body ended before Content-Length bytes were received",
                headers={"Connection": "close"},
            )
        value = json.loads(encoded.decode("utf-8"))
        if not isinstance(value, dict):
            raise ValueError("request body must be a JSON object")
        return value

    def _request_scope(self, path: str) -> str:
        if path in {"/", "/index.html", "/session"}:
            return "session"
        if path == "/health":
            return "public-read"
        if not path.startswith("/v1/") and path != "/capabilities":
            return "static"
        if self.command in {"GET", "HEAD"}:
            return "authenticated-read"
        expensive_markers = (
            "/providers/",
            "/semantic-distillations",
            "/semantic-distillation-incremental-runs",
            "/card-answers",
            "/storyboard-generations",
            "/avatar-executor/jobs",
            "/v1/runs",
        )
        return "expensive-mutation" if any(marker in path for marker in expensive_markers) else "mutation"

    def _consume_rate_limit(self, scope: str) -> None:
        client_ip = str(self.client_address[0])
        decision = self.server.rate_limiter.consume(client_ip, scope)
        self._rate_headers = {
            "RateLimit-Limit": str(decision.limit),
            "RateLimit-Remaining": str(decision.remaining),
            "RateLimit-Reset": str(decision.reset_after),
        }
        if not decision.allowed:
            raise RequestSecurityError(
                HTTPStatus.TOO_MANY_REQUESTS,
                "rate_limited",
                "request rate exceeded the bounded route limit",
                headers={"Retry-After": str(decision.reset_after)},
            )

    def _prepare_request(self) -> urllib.parse.SplitResult:
        try:
            parsed = urllib.parse.urlsplit(self.path)
        except ValueError as error:
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "request_target_invalid",
                "request target is malformed",
            ) from error
        if parsed.scheme or parsed.netloc or not parsed.path.startswith("/"):
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "request_target_invalid",
                "absolute or malformed request targets are not accepted",
            )
        host = self.headers.get("Host", "").strip().lower()
        if not host or host not in self.server.allowed_authorities:
            raise RequestSecurityError(
                HTTPStatus.MISDIRECTED_REQUEST,
                "host_not_allowed",
                "request Host is not configured for this Studio",
            )
        if self.headers.get("Transfer-Encoding"):
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "transfer_encoding_forbidden",
                "chunked or transformed request bodies are not accepted",
            )
        query_keys = {
            key.lower()
            for key, _ in urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
        }
        if query_keys & URL_CREDENTIAL_FIELDS:
            raise RequestSecurityError(
                HTTPStatus.BAD_REQUEST,
                "credentials_in_url_forbidden",
                "credentials are accepted only in protected headers or cookies",
            )
        self._consume_rate_limit("global")
        self._consume_rate_limit(self._request_scope(parsed.path))
        return parsed

    def _authorization_context(self) -> tuple[str | None, str]:
        header = self.headers.get("Authorization", "")
        if header:
            if header.startswith("Bearer ") and secrets.compare_digest(header[7:], self.server.token):
                return "bearer", "ok"
            return None, "invalid-authentication"
        try:
            cookie = SimpleCookie(self.headers.get("Cookie", ""))
        except Exception:
            return None, "invalid-authentication"
        session = cookie.get(SESSION_COOKIE_NAME)
        if not session or not self._valid_session(session.value):
            return None, "invalid-authentication"
        origin = self.headers.get("Origin")
        referer = self.headers.get("Referer")
        fetch_site = self.headers.get("Sec-Fetch-Site", "").lower()
        try:
            if origin and _canonical_origin(origin) not in self.server.public_origins:
                return None, "csrf"
            if referer:
                referer_parts = urllib.parse.urlsplit(referer)
                referer_origin = _canonical_origin(
                    f"{referer_parts.scheme}://{referer_parts.netloc}"
                )
                if referer_origin not in self.server.public_origins:
                    return None, "csrf"
        except ValueError:
            return None, "csrf"
        if fetch_site and fetch_site not in {"same-origin", "none"}:
            return None, "csrf"
        if self.command not in {"GET", "HEAD", "OPTIONS"}:
            if not origin:
                return None, "csrf"
            csrf_cookie = cookie.get(CSRF_COOKIE_NAME)
            csrf_header = self.headers.get(CSRF_HEADER_NAME, "")
            if (
                not csrf_cookie
                or not csrf_header
                or not secrets.compare_digest(csrf_cookie.value, csrf_header)
                or not secrets.compare_digest(csrf_header, self._csrf_token(session.value))
            ):
                return None, "csrf"
        return "session", "ok"

    def _authorized(self) -> bool:
        context, _ = self._authorization_context()
        return context is not None

    def _session_signature(self, payload: str) -> str:
        digest = hmac.new(self.server.token.encode("utf-8"), payload.encode("ascii"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    def _new_session(self) -> str:
        payload = f"{int(time.time())}.{secrets.token_urlsafe(18)}"
        return f"{payload}.{self._session_signature(payload)}"

    def _valid_session(self, value: str) -> bool:
        try:
            issued_text, nonce, signature = value.split(".", 2)
            issued = int(issued_text)
        except (TypeError, ValueError):
            return False
        now = int(time.time())
        if not nonce or issued > now + 60 or now - issued > self.SESSION_MAX_AGE:
            return False
        payload = f"{issued_text}.{nonce}"
        return secrets.compare_digest(signature, self._session_signature(payload))

    def _csrf_token(self, session: str) -> str:
        digest = hmac.new(
            self.server.token.encode("utf-8"),
            f"csrf:{session}".encode("ascii"),
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    def _session_cookie_headers(self) -> list[tuple[str, str]]:
        session = self._new_session()
        secure = "; Secure" if self.server.security_config.secure_cookies else ""
        common = f"SameSite=Strict; Path=/; Max-Age={self.SESSION_MAX_AGE}{secure}"
        return [
            ("Set-Cookie", f"{SESSION_COOKIE_NAME}={session}; HttpOnly; {common}"),
            ("Set-Cookie", f"{CSRF_COOKIE_NAME}={self._csrf_token(session)}; {common}"),
        ]

    def _session_cookie(self) -> str:
        return self._session_cookie_headers()[0][1]

    def _require_auth(self) -> bool:
        context, reason = self._authorization_context()
        if context:
            return True
        try:
            self._consume_rate_limit("auth-failure")
        except RequestSecurityError as error:
            self._json(error.status, error.document(), error.headers)
            return False
        if reason == "csrf":
            self._json(
                HTTPStatus.FORBIDDEN,
                {
                    "ok": False,
                    "code": "csrf_validation_failed",
                    "error": "browser mutations require exact same-origin CSRF proof",
                },
            )
            return False
        self._json(
            HTTPStatus.UNAUTHORIZED,
            {
                "ok": False,
                "code": "authentication_required",
                "error": "bearer authentication or a valid browser session is required",
            },
        )
        return False

    @staticmethod
    def _closed_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> None:
        unknown = sorted(set(query) - allowed)
        if unknown:
            raise ArtifactStoreError(
                "artifact_store_input_invalid",
                f"{label} has unsupported query fields: {', '.join(unknown)}",
            )
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if repeated:
            raise ArtifactStoreError(
                "artifact_store_input_invalid",
                f"{label} query fields must appear once: {', '.join(repeated)}",
            )

    def _require_empty_incremental_distillation_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise ValueError(
                "incremental semantic-distillation reads require an empty request body"
            ) from error
        if length != 0:
            raise ValueError("incremental semantic-distillation reads require an empty request body")

    @staticmethod
    def _reverse_outline_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        unknown = sorted(query)
        if unknown:
            raise ReverseOutlineError(
                "reverse_outline_input_invalid",
                f"{label} does not accept query fields",
                status=400,
                details={"unsupportedFields": unknown},
            )

    def _require_empty_reverse_outline_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise ReverseOutlineError(
                "reverse_outline_input_invalid",
                "reverse-outline reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise ReverseOutlineError(
                "reverse_outline_input_invalid",
                "reverse-outline reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _storyboard_workbench_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        unknown = sorted(query)
        if unknown:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                f"{label} does not accept query fields",
                status=400,
                details={"unsupportedFields": unknown},
            )

    def _require_empty_storyboard_workbench_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                "Storyboard Workbench reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise StoryboardWorkbenchError(
                "storyboard_workbench_contract_invalid",
                "Storyboard Workbench reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _media_handoff_query(query: dict[str, list[str]], label: str) -> None:
        if query:
            raise MediaHandoffError(
                "media_handoff_contract_invalid",
                f"{label} does not accept query fields",
                status=400,
                details={"unsupportedFields": sorted(query)},
            )

    def _require_empty_media_handoff_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise MediaHandoffError(
                "media_handoff_contract_invalid",
                "media handoff reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise MediaHandoffError(
                "media_handoff_contract_invalid",
                "media handoff reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _branch_diff_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if unknown or repeated:
            details = unknown or repeated
            raise BranchDiffError(
                "branch_diff_input_invalid",
                f"{label} has unsupported or repeated query fields: {', '.join(details)}",
                status=400,
            )
        return {key: values[0] for key, values in query.items()}

    @staticmethod
    def _patch_preview_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        unknown = sorted(query)
        if unknown:
            raise PatchPreviewError(
                "patch_preview_input_invalid",
                f"{label} does not accept query fields",
                status=400,
                details={"unsupportedFields": unknown},
            )

    def _require_empty_patch_preview_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise PatchPreviewError(
                "patch_preview_input_invalid",
                "patch preview reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise PatchPreviewError(
                "patch_preview_input_invalid",
                "patch preview reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _partial_merge_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        blank = sorted(
            key for key, values in query.items()
            if values and not values[0].strip()
        )
        if unknown or repeated or blank:
            fields = unknown or repeated or blank
            raise PartialMergeError(
                "partial_merge_input_invalid",
                f"{label} has unsupported, repeated, or blank query fields: {', '.join(fields)}",
                status=400,
            )
        return {key: values[0] for key, values in query.items()}

    def _require_empty_partial_merge_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise PartialMergeError(
                "partial_merge_input_invalid",
                "partial merge reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise PartialMergeError(
                "partial_merge_input_invalid",
                "partial merge reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _writer_generation_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if unknown or repeated:
            fields = unknown or repeated
            raise WriterGenerationError(
                "writer_generation_contract_invalid",
                f"{label} has unsupported or repeated query fields: {', '.join(fields)}",
                status=400,
            )
        return {key: values[0] for key, values in query.items()}

    def _require_empty_writer_generation_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise WriterGenerationError(
                "writer_generation_contract_invalid",
                "Writer generation reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise WriterGenerationError(
                "writer_generation_contract_invalid",
                "Writer generation reads require an empty request body",
                status=400,
            )

    def _require_empty_rewrite_variant_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise RewriteVariantError(
                "rewrite_variant_contract_invalid",
                "rewrite variant reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise RewriteVariantError(
                "rewrite_variant_contract_invalid",
                "rewrite variant reads require an empty request body",
                status=400,
            )

    def _require_empty_rewrite_review_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise RewriteReviewError(
                "rewrite_review_contract_invalid",
                "rewrite review reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise RewriteReviewError(
                "rewrite_review_contract_invalid",
                "rewrite review reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _continuity_sentinel_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        blank = sorted(key for key, values in query.items() if values and not values[0].strip())
        if unknown or repeated or blank:
            fields = unknown or repeated or blank
            raise ContinuitySentinelError(
                "continuity_sentinel_contract_invalid",
                f"{label} has unsupported, repeated, or blank query fields: {', '.join(fields)}",
                status=400,
            )
        return {key: values[0] for key, values in query.items()}

    def _require_empty_continuity_sentinel_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise ContinuitySentinelError(
                "continuity_sentinel_contract_invalid",
                "Continuity Sentinel reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise ContinuitySentinelError(
                "continuity_sentinel_contract_invalid",
                "Continuity Sentinel reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _semantic_review_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if unknown or repeated:
            fields = unknown or repeated
            raise SemanticReviewError(
                "semantic_review_filter_invalid",
                f"{label} has unsupported or repeated query fields: {', '.join(fields)}",
                status=400,
            )
        return {key: values[0] for key, values in query.items()}

    def _require_empty_semantic_review_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise SemanticReviewError(
                "semantic_review_input_invalid",
                "semantic review reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise SemanticReviewError(
                "semantic_review_input_invalid",
                "semantic review reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _experience_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if unknown or repeated:
            details = unknown or repeated
            raise ExperienceIntegrityError(
                "experience_input_invalid",
                f"{label} has unsupported or repeated query fields: {', '.join(details)}",
                status=400,
            )
        return {key: values[0] for key, values in query.items()}

    def _require_empty_experience_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise ExperienceIntegrityError(
                "experience_input_invalid",
                "Experience reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise ExperienceIntegrityError(
                "experience_input_invalid",
                "Experience reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _evidence_anchor_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        if query:
            raise EvidenceAnchorError(
                "evidence_anchor_input_invalid",
                f"{label} does not accept query fields",
                status=400,
            )

    def _require_empty_evidence_anchor_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise EvidenceAnchorError(
                "evidence_anchor_input_invalid",
                "evidence anchor reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise EvidenceAnchorError(
                "evidence_anchor_input_invalid",
                "evidence anchor reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _causality_graph_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        if query:
            raise CausalityGraphError(
                "causality_graph_input_invalid",
                f"{label} does not accept query fields",
                status=400,
                details={"fields": sorted(query)},
            )

    def _require_empty_causality_graph_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise CausalityGraphError(
                "causality_graph_input_invalid",
                "causality graph reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise CausalityGraphError(
                "causality_graph_input_invalid",
                "causality graph reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _temporal_model_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> None:
        unsupported = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if unsupported or repeated:
            raise TemporalModelError(
                "temporal_model_input_invalid",
                f"{label} must use its closed query contract",
                status=400,
                details={"unsupportedFields": unsupported, "repeatedFields": repeated},
            )

    def _require_empty_temporal_model_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise TemporalModelError(
                "temporal_model_input_invalid",
                "temporal model reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise TemporalModelError(
                "temporal_model_input_invalid",
                "temporal model reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _knowledge_state_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
    ) -> dict[str, str]:
        unsupported = sorted(set(query) - allowed)
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if unsupported or repeated:
            raise KnowledgeStateError(
                "knowledge_state_input_invalid",
                f"{label} must use its closed query contract",
                status=400,
                details={"unsupportedFields": unsupported, "repeatedFields": repeated},
            )
        return {key: values[0] for key, values in query.items()}

    def _require_empty_knowledge_state_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise KnowledgeStateError(
                "knowledge_state_input_invalid",
                "knowledge-state reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise KnowledgeStateError(
                "knowledge_state_input_invalid",
                "knowledge-state reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _narrative_thread_query(query: dict[str, list[str]], label: str) -> None:
        if query:
            raise NarrativeThreadError(
                "narrative_thread_input_invalid",
                f"{label} does not accept query fields",
                status=400,
            )

    def _require_empty_narrative_thread_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise NarrativeThreadError(
                "narrative_thread_input_invalid",
                "narrative thread reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise NarrativeThreadError(
                "narrative_thread_input_invalid",
                "narrative thread reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _blind_evaluation_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        if query:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                f"{label} does not accept query fields",
                status=400,
            )

    def _require_empty_blind_evaluation_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "blind evaluation reads require an empty request body",
                status=400,
            ) from error
        if length != 0:
            raise BlindEvaluationError(
                "blind_evaluation_input_invalid",
                "blind evaluation reads require an empty request body",
                status=400,
            )

    @staticmethod
    def _branch_diff_body(
        body: dict[str, Any],
        allowed: set[str],
        required: set[str],
        label: str,
        *,
        deny_actor_override: bool = False,
    ) -> None:
        if deny_actor_override and "actorId" in body:
            raise BranchDiffError(
                "branch_diff_human_authority_required",
                "accepted-head actor identity is derived from authentication and cannot be overridden",
                status=403,
            )
        unknown = sorted(set(body) - allowed)
        missing = sorted(required - set(body))
        if unknown or missing:
            issue = (
                "unsupported fields: " + ", ".join(unknown)
                if unknown
                else "missing fields: " + ", ".join(missing)
            )
            raise BranchDiffError(
                "branch_diff_input_invalid",
                f"{label} has {issue}",
                status=400,
            )

    def _authenticated_revision_actor(self) -> str:
        if not self._authorized():
            raise BranchDiffError(
                "branch_diff_human_authority_required",
                "accepted-head decisions require an authenticated operator",
                status=403,
            )
        return REVISION_HUMAN_ACTOR

    @staticmethod
    def _tag_registry_query(
        query: dict[str, list[str]],
        allowed: set[str],
        label: str,
        required: set[str] | None = None,
    ) -> dict[str, str]:
        unknown = sorted(set(query) - allowed)
        if unknown:
            raise TagRegistryError(
                f"{label} has unsupported query fields",
                code="tag_registry_request_invalid",
                details={"fields": unknown},
            )
        repeated = sorted(key for key, values in query.items() if len(values) != 1)
        if repeated:
            raise TagRegistryError(
                f"{label} query fields must appear once",
                code="tag_registry_request_invalid",
                details={"fields": repeated},
            )
        missing = sorted((required or set()) - set(query))
        if missing:
            raise TagRegistryError(
                f"{label} is missing required query fields",
                code="tag_registry_request_invalid",
                details={"fields": missing},
            )
        return {key: values[0] for key, values in query.items()}

    @staticmethod
    def _subdeck_taxonomy_query(
        query: dict[str, list[str]],
        label: str,
    ) -> None:
        if query:
            raise SubdeckTaxonomyError(
                f"{label} does not accept query fields",
                code="subdeck_taxonomy_request_invalid",
                details={"fields": sorted(query)},
            )

    def _require_empty_subdeck_taxonomy_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise SubdeckTaxonomyError(
                "Subdeck learning-taxonomy reads require an empty request body",
                code="subdeck_taxonomy_request_invalid",
                details={"fields": ["body"]},
            ) from error
        if length != 0:
            raise SubdeckTaxonomyError(
                "Subdeck learning-taxonomy reads require an empty request body",
                code="subdeck_taxonomy_request_invalid",
                details={"fields": ["body"]},
            )

    def _require_empty_semantic_quality_get_body(self) -> None:
        try:
            length = int(self.headers.get("Content-Length", "0") or "0")
        except ValueError as error:
            raise SemanticQualityError(
                "semantic quality reference reads require an empty request body",
                "semantic_quality_request_invalid",
            ) from error
        if length != 0:
            raise SemanticQualityError(
                "semantic quality reference reads require an empty request body",
                "semantic_quality_request_invalid",
            )

    def _serve_asset(self, path: str) -> None:
        relative = "index.html" if path in {"/", "/index.html"} else path.lstrip("/")
        target = (self.server.web_root / relative).resolve()
        if self.server.web_root.resolve() not in target.parents and target != self.server.web_root.resolve():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if not target.is_file():
            target = self.server.web_root / "index.html"
        body = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mimetypes.guess_type(target.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(len(body)))
        self._send_standard_headers(html=target.suffix.lower() in {".html", ".htm"})
        if target.name == "index.html":
            for key, value in self._session_cookie_headers():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self) -> None:
        try:
            parsed = self._prepare_request()
            path = parsed.path
            if path.startswith("/v1/quality/semantic-extraction/") and parsed.query:
                raise SemanticQualityError(
                    "semantic quality reference reads do not accept query fields",
                    "semantic_quality_request_invalid",
                )
            query = urllib.parse.parse_qs(parsed.query)
            if (
                "/experience" in path
                or "/evidence-anchors" in path
                or "/causality-graphs" in path
                or "/temporal-models" in path
                or "/narrative-threads" in path
                or "/knowledge-models" in path
                or "/project-bundles" in path
                or "/blind-evaluations" in path
                or "/reader-profiles" in path
                or "/subdeck-taxonomy" in path
                or "/semantic-distillation-incremental" in path
                or "/reverse-outline" in path
                or "/storyboard-workbench" in path
                or "/media-handoffs" in path
                or "/avatar-councils" in path
                or "/patch-previews" in path
                or "/partial-merges" in path
                or "/partial-merge-acceptances" in path
                or "/semantic-review" in path
                or "/writer-generation" in path
                or "/rewrite-variant" in path
                or "/continuity-sentinel" in path
                or "/ai-jobs" in path
                or "/mode-runs" in path
                or "/tool-authority" in path
                or "/heuristic-semantic-" in path
                or path.startswith("/v1/memory")
                or path.startswith("/v1/wisdom-candidates")
                or path.startswith("/v1/public-docs")
            ):
                query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            if path == "/health":
                with Database(self.server.db_path) as db:
                    avatar_status = HermesAvatarExecutor(db).status(probe=False)
                    self._json(HTTPStatus.OK, {"ok": True, "nodeId": "hapa-wisdom-studio", "version": __version__, "time": utc_now(), "storage": "local-private", "counts": db.counts(), "readiness": readiness_document(self.server.provider_registry, self.server.agent_registry, avatar_status), "runtimeSettings": runtime_settings_document(self.server.provider_registry)})
                return
            if path == "/session":
                self._json(
                    HTTPStatus.OK,
                    {"ok": True, "csrfHeader": CSRF_HEADER_NAME},
                    self._session_cookie_headers(),
                )
                return
            if path == "/capabilities":
                if self._require_auth():
                    with Database(self.server.db_path) as db:
                        avatar_status = HermesAvatarExecutor(db).status(probe=False)
                        self._json(
                            HTTPStatus.OK,
                            capabilities_document(
                                self.server.provider_registry,
                                self.server.agent_registry,
                                avatar_status,
                            ),
                        )
                return
            if not path.startswith("/v1/"):
                self._serve_asset(path)
                return
            if not self._require_auth():
                return
            if path == "/v1/public-docs":
                self._closed_query(query, set(), "public docs index")
                self._json(HTTPStatus.OK, list_public_docs())
                return
            if path.startswith("/v1/public-docs/"):
                self._closed_query(query, set(), "public document")
                document_id = urllib.parse.unquote(path.removeprefix("/v1/public-docs/"))
                self._json(HTTPStatus.OK, read_public_doc(document_id))
                return
            if path.startswith("/v1/memory") or path.startswith("/v1/wisdom-candidates"):
                with Database(self.server.db_path) as db:
                    memory_result = handle_memory_get(db, path, query)
                if memory_result is not None:
                    self._json(memory_result.status, memory_result.document)
                    return
            path_parts = path.strip("/").split("/")
            if (
                len(path_parts) >= 4
                and path_parts[:2] == ["v1", "projects"]
                and path_parts[3] == "ai-jobs"
            ):
                ai_job_result = handle_ai_job_get(
                    self.server.ai_job_runtime,
                    path,
                    query,
                )
                if ai_job_result is not None:
                    self._json(ai_job_result.status, ai_job_result.document)
                    return
            if path == "/v1/readiness":
                with Database(self.server.db_path) as db:
                    avatar_status = HermesAvatarExecutor(db).status(
                        probe=query.get("probe", ["false"])[0].lower() == "true"
                    )
                    self._json(HTTPStatus.OK, readiness_document(self.server.provider_registry, self.server.agent_registry, avatar_status))
                return
            if path == "/v1/provider-contract":
                self._json(HTTPStatus.OK, provider_contract_document())
                return
            if path == "/v1/providers":
                self._json(HTTPStatus.OK, self.server.provider_registry.document())
                return
            if path == "/v1/agent-registry":
                self._json(HTTPStatus.OK, self.server.agent_registry.document())
                return
            if path == "/v1/agent-registry/agents":
                self._json(HTTPStatus.OK, self.server.agent_registry.list())
                return
            if path == "/v1/quality/card-reasoning":
                self._json(
                    HTTPStatus.OK,
                    evaluate_card_reasoning_quality(default_card_reasoning_quality_suite()),
                )
                return
            if path == "/v1/quality/semantic-extraction/reference":
                self._require_empty_semantic_quality_get_body()
                if query:
                    raise SemanticQualityError(
                        "semantic quality reference reads do not accept query fields",
                        "semantic_quality_request_invalid",
                    )
                self._json(
                    HTTPStatus.OK,
                    semantic_quality_reference_report(),
                    {
                        "X-Hapa-Quality-Scope": SEMANTIC_QUALITY_REFERENCE_SCOPE,
                        "X-Hapa-Active-Model-Certified": "false",
                    },
                )
                return
            if path == "/v1/source-registry":
                if query:
                    raise SourceRegistryError(
                        "The source registry document does not accept query fields",
                        code="source_registry_request_invalid",
                        details={"fields": sorted(query)},
                    )
                self._json(HTTPStatus.OK, SourceRegistry().document())
                return
            if path in {"/v1/source-registry/replay", "/v1/source-registry/audit"}:
                if query:
                    raise SourceRegistryError(
                        "Source registry replay does not accept query fields",
                        code="source_registry_request_invalid",
                        details={"fields": sorted(query)},
                    )
                self._json(HTTPStatus.OK, SourceRegistry().assert_replay())
                return
            source_registry_parts = path.strip("/").split("/")
            if (
                len(source_registry_parts) == 4
                and source_registry_parts[:3] == ["v1", "source-registry", "entries"]
            ):
                if query:
                    raise SourceRegistryError(
                        "Source registry entry lookup does not accept query fields",
                        code="source_registry_request_invalid",
                        details={"fields": sorted(query)},
                    )
                source_id = urllib.parse.unquote(source_registry_parts[3])
                self._json(HTTPStatus.OK, SourceRegistry().entry(source_id))
                return
            if (
                len(source_registry_parts) == 4
                and source_registry_parts[:3] == ["v1", "source-registry", "citations"]
            ):
                if query:
                    raise SourceRegistryError(
                        "Source registry citation lookup does not accept query fields",
                        code="source_registry_request_invalid",
                        details={"fields": sorted(query)},
                    )
                locator_id = urllib.parse.unquote(source_registry_parts[3])
                self._json(HTTPStatus.OK, SourceRegistry().citation(locator_id))
                return
            if path == "/v1/tag-registry" or path.startswith("/v1/tag-registry/"):
                try:
                    tag_registry_body_length = int(self.headers.get("Content-Length", "0") or "0")
                except ValueError as error:
                    raise TagRegistryError(
                        "Tag registry reads require an empty request body",
                        code="tag_registry_request_invalid",
                        details={"fields": ["body"]},
                    ) from error
                if tag_registry_body_length != 0:
                    raise TagRegistryError(
                        "Tag registry reads require an empty request body",
                        code="tag_registry_request_invalid",
                        details={"fields": ["body"]},
                    )
                tag_registry = TagRegistry()
                if path == "/v1/tag-registry":
                    self._tag_registry_query(query, set(), "Tag registry document")
                    self._json(HTTPStatus.OK, tag_registry.document())
                    return
                if path in {"/v1/tag-registry/replay", "/v1/tag-registry/audit"}:
                    self._tag_registry_query(query, set(), "Tag registry replay")
                    self._json(HTTPStatus.OK, tag_registry.assert_replay())
                    return
                if path == "/v1/tag-registry/resolve":
                    values = self._tag_registry_query(
                        query,
                        {"value"},
                        "Tag resolution",
                        {"value"},
                    )
                    self._json(HTTPStatus.OK, tag_registry.resolve(values["value"]))
                    return
                if path == "/v1/tag-registry/search":
                    values = self._tag_registry_query(
                        query,
                        {"q", "categoryId", "familyId", "limit", "offset"},
                        "Tag search",
                    )
                    try:
                        limit = int(values.get("limit", "500"))
                        offset = int(values.get("offset", "0"))
                    except ValueError as error:
                        raise TagRegistryError(
                            "Tag search limit and offset must be integers",
                            code="tag_registry_request_invalid",
                            details={"fields": ["limit", "offset"]},
                        ) from error
                    self._json(
                        HTTPStatus.OK,
                        tag_registry.search(
                            values.get("q"),
                            category_id=values.get("categoryId"),
                            family_id=values.get("familyId"),
                            limit=limit,
                            offset=offset,
                        ),
                    )
                    return
                tag_registry_parts = path.strip("/").split("/")
                if len(tag_registry_parts) == 4 and tag_registry_parts[:2] == ["v1", "tag-registry"]:
                    self._tag_registry_query(query, set(), "Tag registry lookup")
                    resource = tag_registry_parts[2]
                    identifier = urllib.parse.unquote(tag_registry_parts[3])
                    lookup = {
                        "tags": tag_registry.get,
                        "categories": tag_registry.category,
                        "families": tag_registry.family,
                        "aliases": tag_registry.alias,
                        "locators": tag_registry.locator,
                        "cards": tag_registry.card_projection,
                    }.get(resource)
                    if lookup is not None:
                        self._json(HTTPStatus.OK, lookup(identifier))
                        return
                self._json(
                    HTTPStatus.NOT_FOUND,
                    {
                        "ok": False,
                        "code": "tag_registry_route_unknown",
                        "message": "Tag registry route not found",
                        "details": {},
                    },
                )
                return
            if path == "/v1/subdeck-taxonomy" or path.startswith("/v1/subdeck-taxonomy/"):
                self._require_empty_subdeck_taxonomy_get_body()
                self._subdeck_taxonomy_query(query, "Subdeck learning-taxonomy read")
                taxonomy = SubdeckTaxonomy()
                if path == "/v1/subdeck-taxonomy":
                    self._json(HTTPStatus.OK, taxonomy.document())
                    return
                if path == "/v1/subdeck-taxonomy/replay":
                    self._json(HTTPStatus.OK, taxonomy.assert_replay())
                    return
                taxonomy_parts = path.strip("/").split("/")
                if (
                    len(taxonomy_parts) == 4
                    and taxonomy_parts[:2] == ["v1", "subdeck-taxonomy"]
                ):
                    resource = taxonomy_parts[2]
                    identifier = urllib.parse.unquote(taxonomy_parts[3])
                    lookup = {
                        "tracks": taxonomy.track,
                        "families": taxonomy.family,
                        "facets": taxonomy.facet,
                        "assignments": taxonomy.assignment,
                        "cards": taxonomy.card_mapping,
                    }.get(resource)
                    if lookup is not None:
                        self._json(HTTPStatus.OK, lookup(identifier))
                        return
                raise SubdeckTaxonomyError(
                    "Subdeck learning-taxonomy route not found",
                    code="subdeck_taxonomy_route_unknown",
                    details={},
                )
            if path.startswith("/v1/providers/"):
                parts = path.strip("/").split("/")
                if len(parts) == 3:
                    self._json(HTTPStatus.OK, self.server.provider_registry.get(parts[2]))
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "provider route not found"})
                return
            with Database(self.server.db_path) as db:
                cards = CardCatalog(db)
                studio = StoryStudio(db)
                engine = WisdomEngine(
                    db,
                    provider_registry=self.server.provider_registry,
                    agent_registry=self.server.agent_registry,
                )
                avatar_executor = HermesAvatarExecutor(db)
                if (
                    len(path_parts) >= 4
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3]
                    in {
                        "heuristic-semantic-migration-template",
                        "heuristic-semantic-projection",
                        "heuristic-semantic-migrations",
                    }
                ):
                    handled, migration_result = handle_heuristic_semantic_migration_get(
                        db,
                        path_parts,
                        query,
                    )
                    if not handled or migration_result is None:
                        raise HeuristicSemanticMigrationError(
                            "heuristic_semantic_migration_route_unknown",
                            "heuristic-to-semantic migration read route does not exist",
                            status=404,
                        )
                    self._json(HTTPStatus.OK, migration_result)
                elif path == "/v1/tool-authority/policy" or (
                    len(path_parts) >= 5
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3:5] == ["tool-authority", "audit"]
                ):
                    authority_result = handle_tool_authority_get(
                        ToolAuthorityStore(db),
                        path,
                        query,
                        actor_id="requester:authenticated-api",
                    )
                    if authority_result is None:
                        raise ToolAuthorityError(
                            "tool_authority_route_unknown",
                            "tool authority read route does not exist",
                            status=404,
                        )
                    self._json(authority_result.status, authority_result.document)
                elif (
                    len(path_parts) >= 4
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3] == "mode-runs"
                ):
                    mode_result = handle_mode_get(
                        ModeOrchestrator(
                            db,
                            StudioModeBackend(
                                db,
                                self.server.provider_registry,
                                engine=engine,
                            ),
                        ),
                        path,
                        query,
                    )
                    if mode_result is None:
                        raise ModeOrchestrationError(
                            "mode_route_unknown",
                            "mode run read route does not exist",
                            status=404,
                        )
                    self._json(mode_result.status, mode_result.document)
                elif (
                    len(path_parts) >= 4
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3]
                    in {"rewrite-variant-template", "rewrite-variants"}
                ):
                    is_rewrite_review = (
                        len(path_parts) >= 6
                        and path_parts[3] == "rewrite-variants"
                        and path_parts[5] == "review"
                    )
                    if is_rewrite_review:
                        self._require_empty_rewrite_review_get_body()
                        review_service = build_rewrite_review_service(
                            db,
                            self.server.provider_registry,
                        )
                        rewrite_store = review_service.rewrites
                    else:
                        self._require_empty_rewrite_variant_get_body()
                        review_service = None
                        rewrite_store = _rewrite_variant_store(
                            db,
                            self.server.provider_registry,
                        )
                    rewrite_result = handle_rewrite_variant_get(
                        rewrite_store,
                        path,
                        query,
                        review_service=review_service,
                    )
                    if rewrite_result is None:
                        raise RewriteVariantError(
                            "rewrite_variant_route_unknown",
                            "rewrite variant read route does not exist",
                            status=404,
                        )
                    self._json(rewrite_result.status, rewrite_result.document)
                elif path == "/v1/avatar-executor":
                    self._json(
                        HTTPStatus.OK,
                        avatar_executor.status(
                            probe=query.get("probe", ["false"])[0].lower() == "true"
                        ),
                    )
                elif path == "/v1/avatar-executor/bindings":
                    self._json(HTTPStatus.OK, {"items": avatar_executor.list_bindings()})
                elif path.startswith("/v1/avatar-executor/jobs/"):
                    parts = path.strip("/").split("/")
                    if len(parts) == 5 and parts[4] == "events":
                        after = int(query.get("after", ["0"])[0])
                        events = avatar_executor.events(parts[3], after=after)
                        if query.get("format", [""])[0] == "sse" or "text/event-stream" in self.headers.get("Accept", ""):
                            self._sse(events)
                        else:
                            self._json(HTTPStatus.OK, {"items": events})
                    elif len(parts) == 5 and parts[4] == "replay":
                        self._json(HTTPStatus.OK, avatar_executor.replay(parts[3]))
                    elif len(parts) == 4:
                        self._json(
                            HTTPStatus.OK,
                            avatar_executor.get_job(
                                parts[3],
                                include_events=query.get("history", ["false"])[0].lower() == "true",
                            ),
                        )
                    else:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "Avatar executor route not found"})
                elif path_parts[:2] == ["v1", "avatar-councils"]:
                    self._json(
                        HTTPStatus.OK,
                        handle_avatar_council_get(db, path_parts, query),
                    )
                elif path == "/v1/activation-bundles":
                    bundles = ActivationBundleRegistry()
                    if query.get("q") or query.get("status"):
                        self._json(HTTPStatus.OK, bundles.query(
                            query.get("q", [None])[0],
                            status=query.get("status", [None])[0],
                        ))
                    else:
                        self._json(HTTPStatus.OK, bundles.document())
                elif path == "/v1/card-relationships":
                    self._json(HTTPStatus.OK, cards.relationships(
                        relation=query.get("relation", [None])[0],
                        source_card_id=query.get("sourceCardId", [None])[0],
                        target_card_id=query.get("targetCardId", [None])[0],
                    ))
                elif path == "/v1/card-dependency-gate":
                    card_ids = [
                        card_id.strip() for value in query.get("cardId", [])
                        for card_id in value.split(",") if card_id.strip()
                    ]
                    satisfied_ids = [
                        card_id.strip() for value in query.get("satisfiedCardId", [])
                        for card_id in value.split(",") if card_id.strip()
                    ]
                    self._json(HTTPStatus.OK, cards.dependency_gate(card_ids, satisfied_ids))
                elif path == "/v1/cards":
                    self._json(HTTPStatus.OK, {"items": cards.list(query.get("deck", [None])[0], query.get("q", [None])[0], int(query.get("limit", ["500"])[0]), int(query.get("offset", ["0"])[0]))})
                elif path == "/v1/decks":
                    self._json(HTTPStatus.OK, {"items": cards.decks()})
                elif path.startswith("/v1/cards/"):
                    item = cards.get(path.rsplit("/", 1)[-1])
                    self._json(HTTPStatus.OK if item else HTTPStatus.NOT_FOUND, item or {"error": "card not found"})
                elif path == "/v1/projects":
                    self._json(HTTPStatus.OK, {"items": studio.list_projects()})
                elif path.startswith("/v1/projects/"):
                    self._get_project_resource(path, query, studio)
                elif path.startswith("/v1/runs/"):
                    item = engine.get_run(path.rsplit("/", 1)[-1])
                    self._json(HTTPStatus.OK if item else HTTPStatus.NOT_FOUND, item or {"error": "run not found"})
                elif path == "/v1/events":
                    after = int(query.get("after", ["0"])[0])
                    limit = min(1000, int(query.get("limit", ["200"])[0]))
                    items = db.all("SELECT * FROM events WHERE sequence>? ORDER BY sequence LIMIT ?", (after, limit))
                    for item in items:
                        item["payload"] = json_load(item.pop("payload_json"), {})
                    self._json(HTTPStatus.OK, {"items": items})
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "route not found"})
        except RequestSecurityError as error:
            self._json(error.status, error.document(), error.headers)
        except AIJobError as error:
            self._json(error.status, error.document())
        except MemoryIntegrityError as error:
            self._json(error.status, error.document())
        except WisdomCandidateError as error:
            self._json(error.status, error.document())
        except CharacterWorkspaceError as error:
            self._json(error.status, error.document())
        except DiagnosticHeatmapError as error:
            self._json(error.status, error.document())
        except ModeOrchestrationError as error:
            self._json(error.status, error.document())
        except ToolAuthorityError as error:
            self._json(error.status, error.document())
        except HeuristicSemanticMigrationError as error:
            self._json(error.status, error.document())
        except ProviderRuntimeError as error:
            self._json(error.status, error.document())
        except CardAnswerError as error:
            self._json(HTTPStatus.CONFLICT, {"ok": False, "code": error.code, "error": str(error)})
        except StoryboardGenerationError as error:
            self._json(HTTPStatus.CONFLICT, {"ok": False, "code": error.code, "error": str(error)})
        except AvatarExecutorError as error:
            self._json(error.status, error.document())
        except AvatarCouncilError as error:
            self._json(error.status, error.document())
        except BranchDiffError as error:
            self._json(error.status, error.document())
        except PatchPreviewError as error:
            self._json(error.status, error.document())
        except PartialMergeAcceptanceError as error:
            self._json(error.status, error.document())
        except PartialMergeError as error:
            self._json(error.status, error.document())
        except WriterGenerationError as error:
            self._json(error.status, error.document())
        except RewriteReviewError as error:
            self._json(error.status, error.document())
        except RewriteVariantError as error:
            self._json(error.status, error.document())
        except OpportunityWorkflowError as error:
            self._json(error.status, {"ok": False, **error.to_dict()})
        except ContinuitySentinelError as error:
            self._json(error.status, error.document())
        except SemanticReviewError as error:
            self._json(error.status, error.document())
        except ReverseOutlineError as error:
            self._json(error.status, error.document())
        except StoryboardWorkbenchError as error:
            self._json(error.status, error.document())
        except MediaHandoffError as error:
            self._json(error.status, error.document())
        except ExperienceIntegrityError as error:
            self._json(error.status, error.document())
        except EvidenceAnchorError as error:
            self._json(error.status, error.document())
        except CausalityGraphError as error:
            self._json(error.status, error.document())
        except TemporalModelError as error:
            self._json(error.status, error.document())
        except NarrativeThreadError as error:
            self._json(error.status, error.document())
        except KnowledgeStateError as error:
            self._json(error.status, error.document())
        except BlindEvaluationError as error:
            self._json(error.status, error.document())
        except ArtifactStoreError as error:
            self._json(error.status, {"ok": False, "code": error.code, "error": str(error)})
        except ProjectBundleError as error:
            self._json(error.status, error.document())
        except (RevisionPassStoreError, RevisionPassPolicyError) as error:
            self._json(error.status, error.document())
        except ActivationBundleSourceAuditError as error:
            self._json(HTTPStatus.CONFLICT, {"ok": False, **error.to_dict()})
        except SourceRegistryError as error:
            if error.code in {"source_registry_source_unknown", "source_registry_locator_unknown"}:
                status = HTTPStatus.NOT_FOUND
            elif error.code == "source_registry_request_invalid":
                status = HTTPStatus.BAD_REQUEST
            else:
                status = HTTPStatus.CONFLICT
            self._json(status, {"ok": False, **error.to_dict()})
        except TagRegistryError as error:
            if error.code in {
                "tag_registry_tag_unknown",
                "tag_registry_category_unknown",
                "tag_registry_family_unknown",
                "tag_registry_alias_unknown",
                "tag_registry_locator_unknown",
                "tag_registry_card_unknown",
            }:
                status = HTTPStatus.NOT_FOUND
            elif error.code in {"tag_registry_request_invalid", "tag_registry_tag_invalid"}:
                status = HTTPStatus.BAD_REQUEST
            else:
                status = HTTPStatus.CONFLICT
            self._json(status, {"ok": False, **error.to_dict()})
        except SubdeckTaxonomyError as error:
            if error.code in {
                "subdeck_taxonomy_track_unknown",
                "subdeck_taxonomy_family_unknown",
                "subdeck_taxonomy_facet_unknown",
                "subdeck_taxonomy_label_unknown",
                "subdeck_taxonomy_card_unknown",
                "subdeck_taxonomy_route_unknown",
            }:
                status = HTTPStatus.NOT_FOUND
            elif error.code == "subdeck_taxonomy_request_invalid":
                status = HTTPStatus.BAD_REQUEST
            else:
                status = HTTPStatus.CONFLICT
            self._json(status, {"ok": False, **error.to_dict()})
        except SemanticQualityError as error:
            status = (
                HTTPStatus.CONFLICT
                if error.code
                in {
                    "semantic_quality_tamper",
                    "semantic_quality_replay_mismatch",
                    "semantic_quality_reference_drift",
                }
                else HTTPStatus.BAD_REQUEST
            )
            self._json(status, {"ok": False, "code": error.code, "error": str(error)})
        except AgentTelemetryError as error:
            self._json(error.status, error.document())
        except PublicDocsError as error:
            self._json(error.status, error.document())
        except (KeyError, ValueError, json.JSONDecodeError) as error:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(error)})
        except Exception:
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "internal request failed"})

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_OPTIONS(self) -> None:
        try:
            self._prepare_request()
            self._json(
                HTTPStatus.METHOD_NOT_ALLOWED,
                {
                    "ok": False,
                    "code": "cross_origin_preflight_not_allowed",
                    "error": "cross-origin API access is not enabled",
                },
                {"Allow": "GET, HEAD, POST, PUT"},
            )
        except RequestSecurityError as error:
            self._json(error.status, error.document(), error.headers)

    def _get_project_resource(self, path: str, query: dict[str, list[str]], studio: StoryStudio) -> None:
        parts = path.strip("/").split("/")
        if len(parts) < 3:
            self._json(HTTPStatus.NOT_FOUND, {"error": "project route not found"})
            return
        project_id = parts[2]
        suffix = parts[3] if len(parts) > 3 else None
        if suffix is None:
            item = studio.get_project(project_id)
        elif suffix == "project-bundles" and len(parts) == 5 and parts[4] == "preview":
            self._closed_query(query, {"scope"}, "project bundle preview")
            scope = query.get("scope", ["private"])[0]
            with tempfile.TemporaryDirectory(prefix="hapa-project-preview-") as directory:
                path = Path(directory) / "preview.hapa.zip"
                exported = ProjectBundle(studio.db.path).create(project_id, path, scope=scope)
                item = {
                    "schemaVersion": "hapa.wisdom-studio.project-bundle-preview.v1",
                    "projectId": project_id,
                    "scope": scope,
                    "manifest": exported["manifest"],
                    "estimatedByteCount": exported["byteCount"],
                    "verified": True,
                    "writePerformed": False,
                    "temporaryExportDiscarded": True,
                }
        elif (
            suffix == "cards"
            and len(parts) >= 6
            and parts[5] == "experience"
        ):
            self._require_empty_experience_get_body()
            card_id = urllib.parse.unquote(parts[4])
            store = ExperienceStore(studio.db)
            assert_experience_scope(studio.db, project_id, card_id)
            if len(parts) == 6:
                values = self._experience_query(
                    query,
                    {"afterSequence", "includeLegacy"},
                    "Experience list",
                )
                include_legacy_text = values.get("includeLegacy", "true").lower()
                if include_legacy_text not in {"true", "false", "1", "0"}:
                    raise ExperienceIntegrityError(
                        "experience_input_invalid",
                        "includeLegacy must be true or false",
                        status=400,
                    )
                try:
                    after_sequence = int(values.get("afterSequence", "0"))
                except ValueError as error:
                    raise ExperienceIntegrityError(
                        "experience_input_invalid",
                        "afterSequence must be an integer",
                        status=400,
                    ) from error
                item = store.list(
                    project_id,
                    card_id,
                    after_sequence=after_sequence,
                    include_legacy=include_legacy_text in {"true", "1"},
                )
            elif len(parts) == 7 and parts[6] == "tail":
                self._experience_query(query, set(), "Experience tail")
                item = store.tail(project_id, card_id)
            elif len(parts) == 7 and parts[6] == "projection":
                self._experience_query(query, set(), "Experience projection")
                item = store.projection(project_id, card_id)
            elif len(parts) == 7 and parts[6] == "health":
                self._experience_query(query, set(), "Experience health")
                item = store.health(project_id, card_id)
            elif len(parts) == 8 and parts[6] == "events":
                self._experience_query(query, set(), "Experience event")
                item = scoped_experience_event(
                    store,
                    project_id,
                    card_id,
                    urllib.parse.unquote(parts[7]),
                )
            else:
                raise ExperienceIntegrityError(
                    "experience_route_unknown",
                    "Experience read route does not exist",
                    status=404,
                )
        elif suffix == "evidence-anchors":
            self._require_empty_evidence_anchor_get_body()
            self._evidence_anchor_query(query, "evidence anchor read")
            store = EvidenceAnchorRebaseStore(studio.db)
            if len(parts) == 5 and parts[4] == "recover":
                assert_evidence_project(studio.db, project_id)
                item = store.recover(project_id)
            elif len(parts) == 5:
                item = scoped_anchor(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] in {"current", "replay"}:
                anchor_id = urllib.parse.unquote(parts[4])
                scoped_anchor(store, project_id, anchor_id)
                if parts[5] == "current":
                    item = quote_redacted_public_document(
                        store.current_projection(project_id, anchor_id)
                    )
                else:
                    item = store.replay_anchor(project_id, anchor_id)
            elif len(parts) in {7, 8} and parts[5] == "rebases":
                anchor_id = urllib.parse.unquote(parts[4])
                rebase_id = urllib.parse.unquote(parts[6])
                rebase = scoped_rebase(store, project_id, anchor_id, rebase_id)
                if len(parts) == 7:
                    item = quote_redacted_public_document(rebase)
                elif parts[7] == "replay":
                    item = store.replay_rebase(project_id, rebase_id)
                else:
                    raise EvidenceAnchorError(
                        "evidence_anchor_route_unknown",
                        "evidence anchor read route does not exist",
                        status=404,
                    )
            elif (
                len(parts) in {9, 10}
                and parts[5] == "rebases"
                and parts[7] == "reviews"
            ):
                anchor_id = urllib.parse.unquote(parts[4])
                rebase_id = urllib.parse.unquote(parts[6])
                review_id = urllib.parse.unquote(parts[8])
                review = scoped_review(
                    store,
                    project_id,
                    anchor_id,
                    rebase_id,
                    review_id,
                )
                if len(parts) == 9:
                    item = quote_redacted_public_document(review)
                elif parts[9] == "replay":
                    item = store.replay_review(project_id, review_id)
                else:
                    raise EvidenceAnchorError(
                        "evidence_anchor_route_unknown",
                        "evidence anchor read route does not exist",
                        status=404,
                    )
            else:
                raise EvidenceAnchorError(
                    "evidence_anchor_route_unknown",
                    "evidence anchor read route does not exist",
                    status=404,
                )
        elif suffix == "causality-graphs":
            self._require_empty_causality_graph_get_body()
            self._causality_graph_query(query, "causality graph read")
            store = CausalityGraphStore(studio.db)
            if len(parts) == 4:
                item = store.list(project_id)
            elif len(parts) == 5:
                item = scoped_causality_graph(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "replay":
                item = scoped_causality_replay(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise CausalityGraphError(
                    "causality_graph_route_unknown",
                    "causality graph read route does not exist",
                    status=404,
                )
        elif suffix == "temporal-models":
            self._require_empty_temporal_model_get_body()
            store = TemporalModelStore(studio.db)
            if len(parts) == 4:
                self._temporal_model_query(query, set(), "temporal model list")
                item = store.list(project_id)
            elif len(parts) == 5:
                self._temporal_model_query(query, set(), "temporal model read")
                item = scoped_temporal_model(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "history":
                self._temporal_model_query(query, set(), "temporal model history")
                item = scoped_temporal_history(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "tickets":
                self._temporal_model_query(query, {"revision", "status"}, "temporal ticket list")
                item = scoped_temporal_tickets(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    revision_id=query.get("revision", [None])[0],
                    status=query.get("status", [None])[0],
                )
            elif len(parts) == 6 and parts[5] == "replay":
                self._temporal_model_query(query, set(), "temporal model replay")
                item = scoped_temporal_replay(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise TemporalModelError(
                    "temporal_model_route_unknown",
                    "temporal model read route does not exist",
                    status=404,
                )
        elif suffix == "narrative-threads":
            self._require_empty_narrative_thread_get_body()
            self._narrative_thread_query(query, "narrative thread read")
            store = NarrativeThreadStore(studio.db)
            if len(parts) == 4:
                item = store.projection(project_id)
            elif len(parts) == 5 and parts[4] == "history":
                item = store.history(project_id)
            elif len(parts) == 5 and parts[4] == "replay":
                item = store.replay(project_id)
            else:
                raise NarrativeThreadError(
                    "narrative_thread_route_unknown",
                    "narrative thread read route does not exist",
                    status=404,
                )
        elif suffix == "knowledge-models":
            self._require_empty_knowledge_state_get_body()
            store = KnowledgeBeliefStateStore(studio.db)
            if len(parts) == 4:
                self._knowledge_state_query(query, set(), "knowledge-state model list")
                item = store.list(project_id)
            elif len(parts) == 5:
                self._knowledge_state_query(query, set(), "knowledge-state model read")
                item = scoped_knowledge_model(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "history":
                self._knowledge_state_query(query, set(), "knowledge-state history")
                item = scoped_knowledge_history(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "tickets":
                values = self._knowledge_state_query(
                    query,
                    {"revision", "status"},
                    "knowledge-state ticket list",
                )
                item = scoped_knowledge_tickets(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    revision_id=values.get("revision"),
                    status=values.get("status"),
                )
            elif len(parts) == 6 and parts[5] == "state":
                values = self._knowledge_state_query(
                    query,
                    {
                        "revision", "event", "occurrence", "unit", "perspectiveKind",
                        "perspectiveId", "identityBindingId",
                    },
                    "knowledge-state point-in-time projection",
                )
                revision_id = values.get("revision")
                if not revision_id:
                    raise KnowledgeStateError(
                        "knowledge_state_input_invalid",
                        "point-in-time projection requires revision",
                        status=400,
                    )
                item = scoped_knowledge_state(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    revision_id=revision_id,
                    event_id=values.get("event"),
                    occurrence_id=values.get("occurrence"),
                    hierarchy_unit_id=values.get("unit"),
                    perspective_kind=values.get("perspectiveKind"),
                    perspective_id=values.get("perspectiveId"),
                    identity_binding_id=values.get("identityBindingId"),
                )
            elif len(parts) == 6 and parts[5] == "dramatic-irony":
                values = self._knowledge_state_query(
                    query,
                    {"revision", "occurrence", "unit", "readerPerspectiveId", "focalizerPerspectiveId"},
                    "dramatic-irony structural gap query",
                )
                required = ("revision", "readerPerspectiveId", "focalizerPerspectiveId")
                missing = [field for field in required if not values.get(field)]
                if missing:
                    raise KnowledgeStateError(
                        "knowledge_state_input_invalid",
                        "dramatic-irony query is missing required fields",
                        status=400,
                        details={"missing": missing},
                    )
                item = scoped_dramatic_irony(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    revision_id=values["revision"],
                    reader_perspective_id=values["readerPerspectiveId"],
                    focalizer_perspective_id=values["focalizerPerspectiveId"],
                    occurrence_id=values.get("occurrence"),
                    hierarchy_unit_id=values.get("unit"),
                )
            elif len(parts) == 6 and parts[5] == "replay":
                self._knowledge_state_query(query, set(), "knowledge-state replay")
                item = scoped_knowledge_replay(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise KnowledgeStateError(
                    "knowledge_state_route_unknown",
                    "knowledge-state read route does not exist",
                    status=404,
                )
        elif suffix == "reader-profiles":
            self._require_empty_blind_evaluation_get_body()
            self._blind_evaluation_query(query, "reader profile read")
            store = BlindEvaluationStore(studio.db)
            if len(parts) == 4:
                item = list_reader_profiles(store, project_id)
            elif len(parts) == 5:
                item = scoped_reader_profile(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise BlindEvaluationError(
                    "blind_evaluation_route_unknown",
                    "reader profile read route does not exist",
                    status=404,
                )
        elif suffix == "blind-evaluations":
            self._require_empty_blind_evaluation_get_body()
            self._blind_evaluation_query(query, "blind evaluation read")
            store = BlindEvaluationStore(studio.db)
            if len(parts) == 4:
                item = list_blind_sessions(store, project_id)
            elif len(parts) == 5:
                item = scoped_blind_session(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "packet":
                item = scoped_blind_packet(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise BlindEvaluationError(
                    "blind_evaluation_route_unknown",
                    "blind evaluation read route does not exist",
                    status=404,
                )
        elif suffix == "storyboard-workbench":
            self._require_empty_storyboard_workbench_get_body()
            self._storyboard_workbench_query(query, "Storyboard Workbench read")
            item = handle_storyboard_workbench_get(studio.db, parts)
        elif suffix == "media-handoffs":
            self._require_empty_media_handoff_get_body()
            self._media_handoff_query(query, "media handoff read")
            item = handle_media_handoff_get(studio.db, parts)
        elif suffix == "reverse-outline":
            self._require_empty_reverse_outline_get_body()
            self._reverse_outline_query(query, "reverse-outline read")
            store = ReverseOutlineStore(studio.db)
            if len(parts) == 4:
                item = store.projection(project_id)
            elif len(parts) == 5 and parts[4] == "plans":
                item = store.list_plans(project_id)
            elif len(parts) == 6 and parts[4] == "plans":
                item = store.get_plan(
                    project_id,
                    urllib.parse.unquote(parts[5]),
                    include_events=True,
                )
                if item is None:
                    raise ReverseOutlineError(
                        "reverse_outline_plan_unknown",
                        "reverse-outline plan does not belong to the project",
                        status=404,
                    )
            elif (
                len(parts) == 7
                and parts[4] == "plans"
                and parts[6] == "replay"
            ):
                item = store.replay_plan(
                    project_id,
                    urllib.parse.unquote(parts[5]),
                )
            else:
                raise ReverseOutlineError(
                    "reverse_outline_route_unknown",
                    "reverse-outline read route does not exist",
                    status=404,
                )
        elif suffix == "patch-previews":
            if len(parts) == 6 and parts[5] == "partial-merge-template":
                self._require_empty_partial_merge_get_body()
                self._partial_merge_query(query, set(), "partial merge template read")
                branches = BranchDiffStore(
                    studio.db,
                    ContentArtifactStore(studio.db),
                )
                previews = PatchPreviewStore(studio.db, branches)
                item = PartialMergeStore(
                    studio.db,
                    branches,
                    previews,
                ).template(project_id, urllib.parse.unquote(parts[4]))
            else:
                self._require_empty_patch_preview_get_body()
                self._patch_preview_query(query, "patch preview read")
                store = PatchPreviewStore(
                    studio.db,
                    BranchDiffStore(studio.db, ContentArtifactStore(studio.db)),
                )
                if len(parts) == 4:
                    item = store.list(project_id)
                elif len(parts) == 5:
                    item = store.preview(
                        project_id,
                        urllib.parse.unquote(parts[4]),
                    )
                elif len(parts) == 6 and parts[5] == "replay":
                    item = store.replay(
                        project_id,
                        urllib.parse.unquote(parts[4]),
                    )
                else:
                    raise PatchPreviewError(
                        "patch_preview_route_unknown",
                        "patch preview read route does not exist",
                        status=404,
                    )
        elif suffix == "partial-merges":
            self._require_empty_partial_merge_get_body()
            allowed = {"revision"} if len(parts) == 5 and parts[4] != "recovery" else set()
            values = self._partial_merge_query(query, allowed, "partial merge read")
            branches = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            previews = PatchPreviewStore(studio.db, branches)
            store = PartialMergeStore(studio.db, branches, previews)
            if len(parts) == 4:
                item = store.list(project_id)
            elif len(parts) == 5 and parts[4] == "recovery":
                item = store.recover(project_id)
            elif len(parts) == 5:
                item = store.get(
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    revision_id=values.get("revision"),
                )
            elif len(parts) == 6 and parts[5] == "replay":
                item = store.replay(
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise PartialMergeError(
                    "partial_merge_route_unknown",
                    "partial merge read route does not exist",
                    status=404,
                )
        elif suffix == "partial-merge-acceptances":
            self._require_empty_partial_merge_get_body()
            self._partial_merge_query(query, set(), "partial acceptance read")
            store = _partial_merge_acceptance_store(
                studio.db,
                self.server.provider_registry,
            )
            if len(parts) == 5 and parts[4] == "recovery":
                item = store.recover(project_id)
            elif len(parts) == 5 and parts[4] == "orphans":
                item = store.scan_orphans(project_id)
            elif len(parts) == 6 and parts[5] == "derived-sentinel-template":
                item = store.derived_sentinel_template(
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 6 and parts[5] == "derived-sentinel-replay":
                item = store.replay_derived_sentinel(
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            elif len(parts) == 5:
                item = store.get(project_id, urllib.parse.unquote(parts[4]))
            elif len(parts) == 6 and parts[5] == "replay":
                item = store.replay(
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            else:
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_route_unknown",
                    "partial acceptance read route does not exist",
                    status=404,
                )
        elif (
            suffix == "revision-diffs"
            and len(parts) == 6
            and parts[5] == "patch-preview-template"
        ):
            self._require_empty_patch_preview_get_body()
            self._patch_preview_query(query, "patch preview template read")
            item = PatchPreviewStore(
                studio.db,
                BranchDiffStore(studio.db, ContentArtifactStore(studio.db)),
            ).template(project_id, urllib.parse.unquote(parts[4]))
        elif suffix == "writer-generation-template" and len(parts) == 4:
            self._require_empty_writer_generation_get_body()
            values = self._writer_generation_query(
                query,
                {
                    "revisionTransactionId", "acceptedProposalId",
                    "patchPreviewProposalId", "patchPreviewRevisionId",
                },
                "Writer generation template read",
            )
            required = {
                "revisionTransactionId", "acceptedProposalId",
                "patchPreviewProposalId", "patchPreviewRevisionId",
            }
            missing = sorted(required - set(values))
            if missing:
                raise WriterGenerationError(
                    "writer_generation_contract_invalid",
                    "Writer generation template requires query fields: " + ", ".join(missing),
                    status=400,
                )
            artifacts = ContentArtifactStore(studio.db)
            branches = BranchDiffStore(studio.db, artifacts)
            previews = PatchPreviewStore(studio.db, branches)
            item = WriterGenerationStore(
                studio.db,
                self.server.provider_registry,
                artifact_store=artifacts,
                branch_store=branches,
                preview_store=previews,
            ).template(project_id, **{
                "revision_transaction_id": values["revisionTransactionId"],
                "accepted_proposal_id": values["acceptedProposalId"],
                "patch_preview_proposal_id": values["patchPreviewProposalId"],
                "patch_preview_revision_id": values["patchPreviewRevisionId"],
            })
        elif suffix == "writer-generations":
            self._require_empty_writer_generation_get_body()
            self._writer_generation_query(query, set(), "Writer generation read")
            artifacts = ContentArtifactStore(studio.db)
            branches = BranchDiffStore(studio.db, artifacts)
            store = WriterGenerationStore(
                studio.db,
                self.server.provider_registry,
                artifact_store=artifacts,
                branch_store=branches,
                preview_store=PatchPreviewStore(studio.db, branches),
            )
            if len(parts) == 4:
                item = store.list(project_id)
            elif len(parts) == 5 and parts[4] == "recover":
                item = store.recover(project_id)
            elif len(parts) == 5:
                item = store.get(project_id, urllib.parse.unquote(parts[4]))
                if item is None:
                    raise WriterGenerationError(
                        "writer_generation_unknown", "Writer generation was not found", status=404,
                    )
            elif len(parts) == 6 and parts[5] == "replay":
                item = store.replay(project_id, urllib.parse.unquote(parts[4]))
            else:
                raise WriterGenerationError(
                    "writer_generation_route_unknown", "Writer generation read route does not exist", status=404,
                )
        elif suffix == "continuity-sentinel-template" and len(parts) == 4:
            self._require_empty_continuity_sentinel_get_body()
            values = self._continuity_sentinel_query(
                query, {"writerVariantId"}, "Continuity Sentinel template read"
            )
            if "writerVariantId" not in values:
                raise ContinuitySentinelError(
                    "continuity_sentinel_contract_invalid",
                    "Continuity Sentinel template requires writerVariantId",
                    status=400,
                )
            artifacts = ContentArtifactStore(studio.db)
            branches = BranchDiffStore(studio.db, artifacts)
            item = ContinuitySentinelStore(
                studio.db, artifacts, branches, PatchPreviewStore(studio.db, branches)
            ).template(project_id, values["writerVariantId"])
        elif suffix == "continuity-sentinels":
            self._require_empty_continuity_sentinel_get_body()
            allowed = {"revisionId"} if len(parts) == 5 and parts[4] != "recover" else set()
            values = self._continuity_sentinel_query(
                query, allowed, "Continuity Sentinel read"
            )
            artifacts = ContentArtifactStore(studio.db)
            branches = BranchDiffStore(studio.db, artifacts)
            store = ContinuitySentinelStore(
                studio.db, artifacts, branches, PatchPreviewStore(studio.db, branches)
            )
            if len(parts) == 4:
                item = store.list(project_id)
            elif len(parts) == 5 and parts[4] == "recover":
                item = store.recover(project_id)
            elif len(parts) == 5:
                item = store.get(
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    revision_id=values.get("revisionId"),
                )
                if item is None:
                    raise ContinuitySentinelError(
                        "continuity_sentinel_unknown", "Continuity Sentinel was not found", status=404
                    )
            elif len(parts) == 6 and parts[5] == "replay":
                item = store.replay(project_id, urllib.parse.unquote(parts[4]))
            else:
                raise ContinuitySentinelError(
                    "continuity_sentinel_route_unknown",
                    "Continuity Sentinel read route does not exist",
                    status=404,
                )
        elif suffix == "revision-head" and len(parts) == 4:
            self._branch_diff_query(query, set(), "revision-head inspection")
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            item = revision_head_document(studio.db, project_id, store)
        elif suffix == "revision-head" and len(parts) == 5 and parts[4] == "history":
            values = self._branch_diff_query(
                query,
                {"afterSequence", "limit"},
                "revision-head history",
            )
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            item = revision_head_history(
                store,
                project_id,
                after_sequence=int(values.get("afterSequence", "0")),
                limit=int(values.get("limit", "500")),
            )
        elif (
            suffix == "revision-head"
            and len(parts) == 6
            and parts[4] == "decisions"
        ):
            self._branch_diff_query(query, set(), "accepted-head decision inspection")
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            item = store.get_decision(project_id, parts[5])
            if item is None:
                raise BranchDiffError(
                    "branch_diff_decision_unknown",
                    "accepted-head decision does not belong to the project",
                    status=404,
                )
        elif suffix == "revision-branches" and len(parts) == 4:
            self._branch_diff_query(query, set(), "revision branch list")
            item = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            ).list_branches(project_id)
        elif suffix == "revision-branches" and len(parts) == 5:
            values = self._branch_diff_query(
                query,
                {"includeDiffs"},
                "revision branch inspection",
            )
            include_text = values.get("includeDiffs", "true").lower()
            if include_text not in {"true", "false", "1", "0"}:
                raise BranchDiffError(
                    "branch_diff_input_invalid",
                    "includeDiffs must be true or false",
                    status=400,
                )
            item = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            ).get_branch(
                project_id,
                parts[4],
                include_diffs=include_text in {"true", "1"},
            )
            if item is None:
                raise BranchDiffError(
                    "branch_diff_branch_unknown",
                    "branch does not belong to the project",
                    status=404,
                )
        elif suffix == "revision-diffs" and len(parts) == 5:
            self._branch_diff_query(query, set(), "revision diff inspection")
            item = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            ).get_diff(project_id, parts[4])
            if item is None:
                raise BranchDiffError(
                    "branch_diff_diff_unknown",
                    "branch diff does not belong to the project",
                    status=404,
                )
        elif (
            suffix == "revision-diffs"
            and len(parts) == 6
            and parts[5] == "replay"
        ):
            self._branch_diff_query(query, set(), "revision diff replay")
            item = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            ).replay_diff(project_id, parts[4])
        elif suffix == "revision-rollbacks" and len(parts) == 5:
            self._branch_diff_query(query, set(), "rollback proposal inspection")
            item = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            ).get_rollback(project_id, parts[4])
            if item is None:
                raise BranchDiffError(
                    "branch_diff_rollback_unknown",
                    "rollback proposal does not belong to the project",
                    status=404,
                )
        elif (
            suffix == "revision-control"
            and len(parts) == 5
            and parts[4] in {"recover", "verify"}
        ):
            self._branch_diff_query(query, set(), "revision control verification")
            item = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            ).recover(project_id)
        elif suffix == "opportunities" and len(parts) == 4:
            item = OpportunityWorkflowStore(studio.db).projection(project_id)
        elif suffix == "opportunities" and len(parts) == 5 and parts[4] == "recover":
            item = OpportunityWorkflowStore(studio.db).recover(project_id)
        elif suffix == "opportunities" and len(parts) == 5:
            item = OpportunityWorkflowStore(studio.db).get(
                project_id,
                urllib.parse.unquote(parts[4]),
            )
        elif suffix == "agent-telemetry" and len(parts) == 4:
            self._closed_query(query, set(), "agent telemetry")
            item = project_agent_telemetry(
                studio.db,
                project_id,
                readiness_document(self.server.provider_registry),
            )
        elif suffix == "workspace":
            item = studio.workspace(project_id)
        elif suffix == "manuscript":
            item = studio.manuscript(project_id, query.get("version", [None])[0])
        elif suffix == "hierarchy":
            item = studio.hierarchy_manifest(
                project_id,
                query.get("version", [None])[0],
                query.get("history", ["0"])[0].lower() in {"1", "true", "yes"},
            )
        elif suffix == "character-network" and len(parts) == 4:
            self._closed_query(query, set(), "character relationship network")
            item = CharacterWorkspace(studio.db).relationship_network(project_id)
        elif suffix == "diagnostic-heatmaps" and len(parts) == 4:
            self._closed_query(query, set(), "diagnostic heatmaps")
            item = DiagnosticHeatmapProjection(studio.db).project(project_id)
        elif suffix == "characters" and len(parts) == 4:
            self._closed_query(query, set(), "character workspace list")
            item = CharacterWorkspace(studio.db).list(project_id)
        elif suffix == "characters" and len(parts) == 5:
            self._closed_query(query, set(), "character workspace detail")
            item = CharacterWorkspace(studio.db).get(
                project_id,
                urllib.parse.unquote(parts[4]),
            )
        elif suffix == "story-objects":
            item = {"items": studio.story_objects(project_id, query.get("type", [None])[0])}
        elif suffix == "story-artifacts" and len(parts) == 4:
            item = studio.list_story_artifacts(
                project_id,
                query.get("type", [None])[0],
                query.get("decisionState", [None])[0],
                query.get("alternativeGroupId", [None])[0],
            )
        elif suffix == "story-artifacts" and len(parts) == 5:
            revision_text = query.get("revision", [None])[0]
            item = studio.get_story_artifact(
                project_id,
                parts[4],
                int(revision_text) if revision_text is not None else None,
                query.get("history", ["0"])[0].lower() in {"1", "true", "yes"},
            )
        elif suffix == "content-artifacts" and len(parts) == 4:
            self._closed_query(
                query,
                {"artifactKind", "ownerType", "ownerId", "relation", "limit"},
                "content-artifact list",
            )
            item = ContentArtifactStore(studio.db).list_references(
                project_id,
                artifact_kind=query.get("artifactKind", [None])[0],
                owner_type=query.get("ownerType", [None])[0],
                owner_id=query.get("ownerId", [None])[0],
                relation=query.get("relation", [None])[0],
                limit=int(query.get("limit", ["10000"])[0]),
            )
        elif suffix == "content-artifacts" and len(parts) == 5 and parts[4] == "verify":
            self._closed_query(query, set(), "content-artifact verification")
            item = ContentArtifactStore(studio.db).verify_project(project_id)
        elif suffix == "content-artifacts" and len(parts) == 5:
            self._closed_query(query, set(), "content-artifact inspection")
            item = ContentArtifactStore(studio.db).get_reference(project_id, parts[4])
            if item is None:
                raise ArtifactStoreOwnershipError()
        elif (
            suffix == "content-artifacts"
            and len(parts) == 6
            and parts[5] == "content"
        ):
            self._closed_query(query, {"representation"}, "content-artifact read")
            item = content_artifact_read_document(
                ContentArtifactStore(studio.db),
                project_id,
                parts[4],
                query.get("representation", ["text"])[0],
            )
        elif (
            suffix == "content-artifacts"
            and len(parts) == 6
            and parts[5] == "replay"
        ):
            self._closed_query(query, set(), "content-artifact replay")
            item = ContentArtifactStore(studio.db).replay_reference(project_id, parts[4])
        elif suffix == "semantic-distillation-plan" and len(parts) == 4:
            item = SemanticDistillationService(
                studio.db,
                self.server.provider_registry,
            ).plan(
                project_id,
                query.get("version", [None])[0],
                unit_type=query.get("unitType", ["scene"])[0],
            )
        elif suffix == "semantic-distillation-incremental-plan" and len(parts) == 4:
            self._require_empty_incremental_distillation_get_body()
            self._closed_query(
                query,
                {"version", "baseVersion", "unitType"},
                "incremental semantic-distillation plan",
            )
            item = SemanticDistillationService(
                studio.db,
                self.server.provider_registry,
            ).incremental_plan(
                project_id,
                query.get("version", [None])[0],
                base_manuscript_version_id=query.get("baseVersion", [None])[0],
                unit_type=query.get("unitType", ["scene"])[0],
            )
        elif suffix == "semantic-distillation-incremental-runs" and len(parts) == 5:
            self._require_empty_incremental_distillation_get_body()
            self._closed_query(
                query,
                set(),
                "incremental semantic-distillation run status",
            )
            item = studio.semantic_distillations.get_incremental_run(parts[4])
            if item and item["run"]["projectId"] != project_id:
                item = None
        elif suffix == "semantic-review":
            self._require_empty_semantic_review_get_body()
            store = SemanticReviewWorkbench(studio.db)
            if len(parts) == 4:
                values = self._semantic_review_query(
                    query,
                    {
                        "candidateClass",
                        "storyObjectType",
                        "relationshipType",
                        "reviewStatus",
                        "sourceKind",
                        "currentVersionOnly",
                    },
                    "semantic review queue",
                )
                raw_current = values.get("currentVersionOnly", "false").lower()
                if raw_current not in {"0", "1", "false", "true", "no", "yes"}:
                    raise SemanticReviewError(
                        "semantic_review_filter_invalid",
                        "currentVersionOnly must be one boolean value",
                        status=400,
                    )
                item = store.projection(
                    project_id,
                    candidate_class=values.get("candidateClass"),
                    story_object_type=values.get("storyObjectType"),
                    relationship_type=values.get("relationshipType"),
                    review_status=values.get("reviewStatus"),
                    source_kind=values.get("sourceKind"),
                    current_version_only=raw_current in {"1", "true", "yes"},
                )
            elif len(parts) == 5 and parts[4] == "recover":
                self._semantic_review_query(query, set(), "semantic review recovery")
                item = store.recover(project_id)
            elif len(parts) == 6 and parts[5] == "replay":
                self._semantic_review_query(query, set(), "semantic review replay")
                item = store.replay(project_id, urllib.parse.unquote(parts[4]))
            else:
                raise SemanticReviewError(
                    "semantic_review_route_unknown",
                    "semantic review read route does not exist",
                    status=404,
                )
        elif suffix == "semantic-candidates" and len(parts) == 4:
            item = studio.semantic_candidate_queue(
                project_id,
                semantic_kind=query.get("kind", [None])[0],
                review_status=query.get("reviewStatus", [None])[0],
                manuscript_version_id=query.get("version", [None])[0],
                hierarchy_unit_id=query.get("unitId", [None])[0],
                current_version_only=query.get("allVersions", ["0"])[0].lower() not in {"1", "true", "yes"},
                include_history=query.get("history", ["0"])[0].lower() in {"1", "true", "yes"},
                limit=int(query.get("limit", ["500"])[0]),
            )
        elif suffix == "semantic-candidates" and len(parts) == 5:
            item = studio.get_semantic_candidate(
                project_id,
                parts[4],
                query.get("history", ["1"])[0].lower() in {"1", "true", "yes"},
            )
        elif suffix == "semantic-distillation-batches" and len(parts) == 5:
            item = studio.semantic_distillations.get_batch(parts[4], include_payload=True)
            if item and item["projectId"] != project_id:
                item = None
        elif suffix == "card-answers" and len(parts) == 4:
            allowed = {"version", "status", "view", "activationBundleId", "deck", "subdeck", "tagId"}
            unknown = sorted(set(query) - allowed)
            repeated = sorted(key for key, values in query.items() if len(values) != 1)
            if unknown or repeated:
                problems = []
                if unknown:
                    problems.append("unsupported query fields: " + ", ".join(unknown))
                if repeated:
                    problems.append("query fields must appear once: " + ", ".join(repeated))
                raise CardAnswerError(
                    "Card-answer coverage query is invalid (" + "; ".join(problems) + ")",
                    "card_answer_coverage_query_invalid",
                )
            item = CardAnswerService(studio.db, self.server.provider_registry).coverage(
                project_id,
                manuscript_version_id=query.get("version", [None])[0],
                status=query.get("status", [None])[0],
                view=query.get("view", ["all"])[0],
                activation_bundle_id=query.get("activationBundleId", [None])[0],
                deck=query.get("deck", [None])[0],
                subdeck=query.get("subdeck", [None])[0],
                tag_id=query.get("tagId", [None])[0],
            )
        elif suffix == "storyboard-generation-inputs" and len(parts) == 4:
            item = StoryboardGenerationService(
                studio.db,
                self.server.provider_registry,
            ).inputs(project_id)
        elif suffix == "revision-passes" and len(parts) == 4:
            item = RevisionPassService(studio.db).inspect(project_id)
        elif suffix == "revision-passes" and len(parts) == 5 and parts[4] == "history":
            item = RevisionPassService(studio.db).history(
                project_id,
                include_decisions=query.get("decisions", ["1"])[0].lower() in {"1", "true", "yes"},
            )
        elif suffix == "revision-passes" and len(parts) == 5 and parts[4] == "targets":
            item = RevisionPassService(studio.db).target_catalog(
                project_id,
                query.get("passId", ["macro-architecture"])[0],
                offset=int(query.get("offset", ["0"])[0]),
                limit=int(query.get("limit", ["500"])[0]),
                query=query.get("q", [None])[0],
            )
        elif suffix == "answers":
            item = {"items": studio.answers(project_id)}
        else:
            self._json(HTTPStatus.NOT_FOUND, {"error": "project route not found"})
            return
        self._json(HTTPStatus.OK if item else HTTPStatus.NOT_FOUND, item or {"error": "project not found"})

    def do_POST(self) -> None:
        try:
            parsed = self._prepare_request()
            if not self._require_auth():
                return
            path = parsed.path
            if path.startswith("/v1/quality/semantic-extraction/") and parsed.query:
                raise SemanticQualityError(
                    "semantic quality mutations do not accept query fields",
                    "semantic_quality_request_invalid",
                )
            if "partial-merge-acceptances" in path.split("/") and parsed.query:
                raise PartialMergeAcceptanceError(
                    "partial_merge_acceptance_contract_invalid",
                    "partial acceptance mutations do not accept query fields",
                    status=400,
                )
            if parsed.query and any(
                segment in path.split("/")
                for segment in {
                    "revision-branches",
                    "revision-diffs",
                    "revision-rollbacks",
                    "revision-head",
                    "revision-control",
                    "patch-previews",
                    "partial-merges",
                    "writer-generations",
                    "continuity-sentinels",
                }
            ):
                parsed_mutation_query = urllib.parse.parse_qs(
                    parsed.query, keep_blank_values=True
                )
                if "partial-merges" in path.split("/"):
                    self._partial_merge_query(
                        parsed_mutation_query,
                        set(),
                        "partial merge mutation",
                    )
                elif "writer-generations" in path.split("/"):
                    self._writer_generation_query(
                        parsed_mutation_query,
                        set(),
                        "Writer generation mutation",
                    )
                elif "continuity-sentinels" in path.split("/"):
                    self._continuity_sentinel_query(
                        parsed_mutation_query,
                        set(),
                        "Continuity Sentinel mutation",
                    )
                elif "patch-previews" in path.split("/"):
                    self._patch_preview_query(
                        parsed_mutation_query,
                        "patch preview mutation",
                    )
                else:
                    self._branch_diff_query(
                        parsed_mutation_query,
                        set(),
                        "revision control mutation",
                    )
            if "/experience" in path and parsed.query:
                self._experience_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    set(),
                    "Experience mutation",
                )
            if "/evidence-anchors" in path and parsed.query:
                self._evidence_anchor_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "evidence anchor mutation",
                )
            if "/causality-graphs" in path and parsed.query:
                self._causality_graph_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "causality graph mutation",
                )
            if "/temporal-models" in path and parsed.query:
                self._temporal_model_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    set(),
                    "temporal model mutation",
                )
            if "/narrative-threads" in path and parsed.query:
                self._narrative_thread_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "narrative thread mutation",
                )
            if "/knowledge-models" in path and parsed.query:
                self._knowledge_state_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    set(),
                    "knowledge-state mutation",
                )
            if (
                "/blind-evaluations" in path or "/reader-profiles" in path
            ) and parsed.query:
                self._blind_evaluation_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "blind evaluation mutation",
                )
            if "/semantic-distillation-incremental-runs" in path and parsed.query:
                self._closed_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    set(),
                    "incremental semantic-distillation mutation",
                )
            if "/reverse-outline" in path and parsed.query:
                self._reverse_outline_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "reverse-outline mutation",
                )
            if "/storyboard-workbench" in path and parsed.query:
                self._storyboard_workbench_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "Storyboard Workbench mutation",
                )
            if "/media-handoffs" in path and parsed.query:
                self._media_handoff_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    "media handoff mutation",
                )
            if "/avatar-councils" in path and parsed.query:
                raise AvatarCouncilError(
                    "avatar_council_contract_invalid",
                    "Avatar Council mutations do not accept query fields.",
                    status=400,
                )
            if "/semantic-review" in path and parsed.query:
                self._semantic_review_query(
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    set(),
                    "semantic review mutation",
                )
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError) as error:
                if "/avatar-councils" in path:
                    raise AvatarCouncilError(
                        "avatar_council_contract_invalid",
                        "Avatar Council mutation requires one valid JSON object.",
                        status=400,
                    ) from error
                if "/evidence-anchors" in path:
                    raise EvidenceAnchorError(
                        "evidence_anchor_input_invalid",
                        "evidence anchor mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/causality-graphs" in path:
                    raise CausalityGraphError(
                        "causality_graph_input_invalid",
                        "causality graph mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/temporal-models" in path:
                    raise TemporalModelError(
                        "temporal_model_input_invalid",
                        "temporal model mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/narrative-threads" in path:
                    raise NarrativeThreadError(
                        "narrative_thread_input_invalid",
                        "narrative thread mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/knowledge-models" in path:
                    raise KnowledgeStateError(
                        "knowledge_state_input_invalid",
                        "knowledge-state mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/blind-evaluations" in path or "/reader-profiles" in path:
                    raise BlindEvaluationError(
                        "blind_evaluation_input_invalid",
                        "blind evaluation mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/patch-previews" in path:
                    raise PatchPreviewError(
                        "patch_preview_input_invalid",
                        "patch preview mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/partial-merges" in path and path.endswith("/acceptances"):
                    raise PartialMergeAcceptanceError(
                        "partial_merge_acceptance_contract_invalid",
                        "partial acceptance mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/partial-merge-acceptances" in path:
                    raise PartialMergeAcceptanceError(
                        "partial_merge_acceptance_contract_invalid",
                        "partial acceptance mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/partial-merges" in path:
                    raise PartialMergeError(
                        "partial_merge_input_invalid",
                        "partial merge mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/writer-generations" in path:
                    raise WriterGenerationError(
                        "writer_generation_contract_invalid",
                        "Writer generation mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/rewrite-variants" in path:
                    raise RewriteVariantError(
                        "rewrite_variant_contract_invalid",
                        "rewrite variant mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/continuity-sentinels" in path:
                    raise ContinuitySentinelError(
                        "continuity_sentinel_contract_invalid",
                        "Continuity Sentinel mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/mode-runs" in path:
                    raise ModeOrchestrationError(
                        "mode_contract_invalid",
                        "mode run mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/semantic-review" in path:
                    raise SemanticReviewError(
                        "semantic_review_input_invalid",
                        "semantic review mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/storyboard-workbench" in path:
                    raise StoryboardWorkbenchError(
                        "storyboard_workbench_contract_invalid",
                        "Storyboard Workbench mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/media-handoffs" in path:
                    raise MediaHandoffError(
                        "media_handoff_contract_invalid",
                        "media handoff mutation requires one valid JSON object",
                        status=400,
                    ) from error
                if "/heuristic-semantic-migrations" in path:
                    raise HeuristicSemanticMigrationError(
                        "heuristic_semantic_migration_contract_invalid",
                        "heuristic-to-semantic migration requires one valid JSON object",
                        status=400,
                    ) from error
                raise
            if path.startswith("/v1/memory") or path.startswith("/v1/wisdom-candidates"):
                with Database(self.server.db_path) as db:
                    memory_result = handle_memory_post(
                        db,
                        self.server.provider_registry,
                        path,
                        urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                        body,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
                if memory_result is not None:
                    self._json(memory_result.status, memory_result.document)
                    return
            path_parts = path.strip("/").split("/")
            if (
                len(path_parts) >= 4
                and path_parts[:2] == ["v1", "projects"]
                and path_parts[3] == "ai-jobs"
            ):
                ai_job_result = handle_ai_job_post(
                    self.server.ai_job_runtime,
                    path,
                    urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                    body,
                    actor_id="requester:authenticated-api",
                )
                if ai_job_result is not None:
                    self._json(ai_job_result.status, ai_job_result.document)
                    return
            if path == "/v1/agent-registry/resolve":
                unknown = sorted(set(body) - {"agentId", "role", "requiredCapabilities"})
                if unknown:
                    raise ValueError(
                        "Agent Registry resolution request has unsupported fields: "
                        + ", ".join(unknown)
                    )
                result = self.server.agent_registry.resolve(
                    body.get("agentId"),
                    body["role"],
                    body.get("requiredCapabilities", []),
                )
                self._json(HTTPStatus.OK, result)
                return
            if path.startswith("/v1/providers/"):
                parts = path.strip("/").split("/")
                if len(parts) == 4 and parts[3] == "probe":
                    result = self.server.provider_registry.probe(
                        parts[2],
                        depth=body.get("depth", "reachability"),
                        model_id=body.get("modelId"),
                    )
                elif len(parts) == 4 and parts[3] == "invoke":
                    result = self.server.provider_registry.invoke(
                        parts[2],
                        body["request"],
                        model_id=body["modelId"],
                    )
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "provider route not found"})
                    return
                self._json(HTTPStatus.OK, result)
                return
            if path == "/v1/quality/card-reasoning/evaluate":
                unknown = sorted(set(body) - {"suite", "thresholds"})
                if unknown:
                    raise ValueError(
                        "quality evaluation request has unsupported fields: "
                        + ", ".join(unknown)
                    )
                result = evaluate_card_reasoning_quality(
                    body.get("suite") or default_card_reasoning_quality_suite(),
                    body.get("thresholds"),
                )
                self._json(HTTPStatus.OK, result)
                return
            if path == "/v1/quality/semantic-extraction/evaluate":
                allowed = {"suite", "thresholds"}
                unknown = sorted(set(body) - allowed)
                missing = sorted({"suite"} - set(body))
                if unknown or missing:
                    issue = (
                        "unsupported fields: " + ", ".join(unknown)
                        if unknown
                        else "missing fields: " + ", ".join(missing)
                    )
                    raise SemanticQualityError(
                        "semantic quality evaluation request has " + issue,
                        "semantic_quality_request_invalid",
                    )
                result = evaluate_semantic_quality(body["suite"], body.get("thresholds"))
                self._json(
                    HTTPStatus.OK,
                    result,
                    {"X-Hapa-Active-Model-Certified": "false"},
                )
                return
            if path == "/v1/quality/semantic-extraction/replay":
                allowed = {"report"}
                unknown = sorted(set(body) - allowed)
                missing = sorted(allowed - set(body))
                if unknown or missing:
                    issue = (
                        "unsupported fields: " + ", ".join(unknown)
                        if unknown
                        else "missing fields: " + ", ".join(missing)
                    )
                    raise SemanticQualityError(
                        "semantic quality reference replay request has " + issue,
                        "semantic_quality_request_invalid",
                    )
                result = replay_semantic_quality_reference(body["report"])
                self._json(
                    HTTPStatus.OK,
                    result,
                    {
                        "X-Hapa-Quality-Scope": SEMANTIC_QUALITY_REFERENCE_SCOPE,
                        "X-Hapa-Active-Model-Certified": "false",
                    },
                )
                return
            with Database(self.server.db_path) as db:
                cards = CardCatalog(db)
                studio = StoryStudio(db)
                engine = WisdomEngine(
                    db,
                    provider_registry=self.server.provider_registry,
                    agent_registry=self.server.agent_registry,
                )
                avatar_executor = HermesAvatarExecutor(db)
                actor = body.get("actorId", "human:operator")
                avatar_actor = "requester:authenticated-api"
                if (
                    len(path_parts) >= 4
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3] == "heuristic-semantic-migrations"
                ):
                    handled, migration_result = handle_heuristic_semantic_migration_post(
                        db,
                        path_parts,
                        urllib.parse.parse_qs(
                            parsed.query, keep_blank_values=True
                        ),
                        body,
                        actor_id=REVISION_HUMAN_ACTOR,
                    )
                    if not handled or migration_result is None:
                        raise HeuristicSemanticMigrationError(
                            "heuristic_semantic_migration_route_unknown",
                            "heuristic-to-semantic migration write route does not exist",
                            status=404,
                        )
                    self._json(HTTPStatus.OK, migration_result)
                    return
                if (
                    len(path_parts) >= 4
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3] == "mode-runs"
                ):
                    mode_result = handle_mode_post(
                        ModeOrchestrator(
                            db,
                            StudioModeBackend(
                                db,
                                self.server.provider_registry,
                                engine=engine,
                            ),
                        ),
                        path,
                        urllib.parse.parse_qs(parsed.query, keep_blank_values=True),
                        body,
                        actor_id="requester:authenticated-api",
                    )
                    if mode_result is None:
                        raise ModeOrchestrationError(
                            "mode_route_unknown",
                            "mode run mutation route does not exist",
                            status=404,
                        )
                    self._json(mode_result.status, mode_result.document)
                    return
                if (
                    len(path_parts) >= 4
                    and path_parts[:2] == ["v1", "projects"]
                    and path_parts[3] == "rewrite-variants"
                ):
                    rewrite_result = handle_rewrite_variant_post(
                        _rewrite_variant_store(db, self.server.provider_registry),
                        path,
                        urllib.parse.parse_qs(
                            parsed.query, keep_blank_values=True
                        ),
                        body,
                        actor_id="requester:authenticated-api",
                    )
                    if rewrite_result is None:
                        raise RewriteVariantError(
                            "rewrite_variant_route_unknown",
                            "rewrite variant mutation route does not exist",
                            status=404,
                        )
                    self._json(rewrite_result.status, rewrite_result.document)
                    return
                if path_parts[:2] == ["v1", "avatar-councils"]:
                    result = handle_avatar_council_post(
                        db,
                        path_parts,
                        body,
                        actor_id=avatar_actor,
                    )
                elif path == "/v1/avatar-executor/bindings":
                    resolution = self.server.agent_registry.resolve(
                        body.get("agentId"),
                        body["role"],
                        [body["capabilityId"]],
                    )
                    if not resolution.get("resolved"):
                        reason = resolution.get("reason") or {}
                        raise AvatarExecutorError(
                            reason.get("code", "registry_identity_unresolved"),
                            reason.get("message", "The Registry identity is not eligible for executor binding."),
                        )
                    result = avatar_executor.create_binding(
                        resolution,
                        profile_id=body["profileId"],
                        endpoint=body.get("endpoint", "http://127.0.0.1:8642"),
                        expected_model_id=body.get("expectedModelId"),
                        capability_id=body["capabilityId"],
                        provider_version=body["providerVersion"],
                        model_version=body["modelVersion"],
                        registry_event_sequence=body.get("registryEventSequence", 0),
                        allowed_toolsets=body.get("allowedToolsets"),
                        profile_attestation=body["profileAttestation"],
                        actor_id=avatar_actor,
                    )
                elif path == "/v1/avatar-executor/jobs":
                    result = avatar_executor.start(
                        body["request"],
                        actor_id=avatar_actor,
                        timeout_seconds=body.get("timeoutSeconds", 180),
                        fallback_policy=body.get("fallbackPolicy", "none"),
                    )
                elif path.startswith("/v1/avatar-executor/jobs/"):
                    parts = path.strip("/").split("/")
                    if len(parts) != 5:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "Avatar executor route not found"})
                        return
                    job_id, action = parts[3], parts[4]
                    if action == "refresh":
                        result = avatar_executor.refresh(job_id, actor_id=avatar_actor)
                    elif action == "sync-events":
                        avatar_executor.ingest_events(
                            job_id,
                            timeout=body.get("timeoutSeconds"),
                            actor_id=avatar_actor,
                        )
                        result = avatar_executor.get_job(job_id, include_events=True)
                    elif action == "approval":
                        result = avatar_executor.approve(
                            job_id, body["choice"], actor_id=avatar_actor
                        )
                    elif action == "cancel":
                        result = avatar_executor.cancel(job_id, actor_id=avatar_actor)
                    else:
                        self._json(HTTPStatus.NOT_FOUND, {"error": "Avatar executor route not found"})
                        return
                elif path == "/v1/activation-bundles/retrieve":
                    result = ActivationBundleRegistry().retrieve(body.get("bundleIds", []), role=body.get("role"))
                    if result["code"] != "ok":
                        self._json(HTTPStatus.CONFLICT, result)
                        return
                elif path == "/v1/cards/import":
                    if set(body) != {"catalogId"}:
                        raise RequestSecurityError(
                            HTTPStatus.BAD_REQUEST,
                            "catalog_import_request_invalid",
                            "Card import accepts only one configured catalog identity",
                        )
                    result = cards.import_csv(
                        self.server.canonical_catalog(body["catalogId"]),
                        "requester:authenticated-api",
                    )
                    result["catalogId"] = CANONICAL_CARD_CATALOG_ID
                elif path == "/v1/projects":
                    result = studio.create_project(body["name"], body.get("kind", "novel"), body.get("constitution"), actor)
                elif path == "/v1/card-routes/preview":
                    result = engine.preview_route(body, actor)
                elif path == "/v1/runs":
                    result = engine.run(body, actor)
                elif path.startswith("/v1/projects/"):
                    result = self._post_project_resource(
                        path,
                        body,
                        studio,
                        actor,
                        SemanticDistillationService(db, self.server.provider_registry),
                    )
                elif path.startswith("/v1/story-objects/") and path.endswith("/revise"):
                    object_id = path.strip("/").split("/")[2]
                    result = studio.revise_story_object(object_id, body.get("patch", {}), actor, body.get("truthStatus", "human-asserted"))
                elif path.startswith("/v1/proposals/") and path.endswith("/decision"):
                    proposal_id = path.strip("/").split("/")[2]
                    unknown = sorted(set(body) - {"decision", "rationale"})
                    if unknown:
                        raise ValueError(
                            "proposal decision has unsupported fields: "
                            + ", ".join(unknown)
                        )
                    if "decision" not in body:
                        raise ValueError("proposal decision requires decision")
                    result = engine.decide_proposal(
                        proposal_id,
                        body["decision"],
                        body.get("rationale", ""),
                        REVISION_HUMAN_ACTOR,
                    )
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "route not found"})
                    return
            self._json(HTTPStatus.OK, result)
        except RequestSecurityError as error:
            self._json(error.status, error.document(), error.headers)
        except AIJobError as error:
            self._json(error.status, error.document())
        except MemoryIntegrityError as error:
            self._json(error.status, error.document())
        except WisdomCandidateError as error:
            self._json(error.status, error.document())
        except CharacterWorkspaceError as error:
            self._json(error.status, error.document())
        except DiagnosticHeatmapError as error:
            self._json(error.status, error.document())
        except ModeOrchestrationError as error:
            self._json(error.status, error.document())
        except ToolAuthorityError as error:
            self._json(error.status, error.document())
        except HeuristicSemanticMigrationError as error:
            self._json(error.status, error.document())
        except UnavailableModeError as error:
            self._json(HTTPStatus.CONFLICT, {
                "ok": False,
                "code": "mode_unavailable",
                "error": str(error),
                "mode": error.mode,
                "modeReadiness": error.mode_status,
                "readiness": readiness_document(
                    self.server.provider_registry,
                    self.server.agent_registry,
                ),
            })
        except CardProtocolError as error:
            self._json(error.status, error.document())
        except CardAnswerError as error:
            self._json(HTTPStatus.CONFLICT, {"ok": False, "code": error.code, "error": str(error)})
        except StoryboardGenerationError as error:
            self._json(HTTPStatus.CONFLICT, {"ok": False, "code": error.code, "error": str(error)})
        except AvatarExecutorError as error:
            self._json(error.status, error.document())
        except AvatarCouncilError as error:
            self._json(error.status, error.document())
        except BranchDiffError as error:
            self._json(error.status, error.document())
        except PatchPreviewError as error:
            self._json(error.status, error.document())
        except PartialMergeAcceptanceError as error:
            self._json(error.status, error.document())
        except PartialMergeError as error:
            self._json(error.status, error.document())
        except WriterGenerationError as error:
            self._json(error.status, error.document())
        except RewriteVariantError as error:
            self._json(error.status, error.document())
        except OpportunityWorkflowError as error:
            self._json(error.status, {"ok": False, **error.to_dict()})
        except ContinuitySentinelError as error:
            self._json(error.status, error.document())
        except SemanticReviewError as error:
            self._json(error.status, error.document())
        except ReverseOutlineError as error:
            self._json(error.status, error.document())
        except StoryboardWorkbenchError as error:
            self._json(error.status, error.document())
        except MediaHandoffError as error:
            self._json(error.status, error.document())
        except ExperienceIntegrityError as error:
            self._json(error.status, error.document())
        except EvidenceAnchorError as error:
            self._json(error.status, error.document())
        except CausalityGraphError as error:
            self._json(error.status, error.document())
        except TemporalModelError as error:
            self._json(error.status, error.document())
        except NarrativeThreadError as error:
            self._json(error.status, error.document())
        except KnowledgeStateError as error:
            self._json(error.status, error.document())
        except BlindEvaluationError as error:
            self._json(error.status, error.document())
        except ArtifactStoreError as error:
            self._json(error.status, {"ok": False, "code": error.code, "error": str(error)})
        except ProjectBundleError as error:
            self._json(error.status, error.document())
        except (RevisionPassStoreError, RevisionPassPolicyError) as error:
            self._json(error.status, error.document())
        except ProviderRuntimeError as error:
            self._json(error.status, error.document())
        except ActivationBundleSourceAuditError as error:
            self._json(HTTPStatus.CONFLICT, {"ok": False, **error.to_dict()})
        except StaleStoryArtifactError as error:
            self._json(HTTPStatus.CONFLICT, {
                "ok": False,
                "code": "stale_story_artifact_parent",
                "error": str(error),
            })
        except StaleDistillationReviewError as error:
            self._json(HTTPStatus.CONFLICT, {
                "ok": False,
                "code": "stale_semantic_candidate_review",
                "error": str(error),
            })
        except SemanticQualityError as error:
            status = (
                HTTPStatus.CONFLICT
                if error.code
                in {
                    "semantic_quality_tamper",
                    "semantic_quality_replay_mismatch",
                    "semantic_quality_reference_drift",
                }
                else HTTPStatus.BAD_REQUEST
            )
            self._json(status, {"ok": False, "code": error.code, "error": str(error)})
        except (KeyError, ValueError, json.JSONDecodeError) as error:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(error)})
        except Exception:
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "internal request failed"})

    def do_PUT(self) -> None:
        try:
            parsed = self._prepare_request()
            if not self._require_auth():
                return
            path = parsed.path
            body = self._read_json()
            if path != "/v1/provider-selection":
                self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "route not found"})
                return
            result = self.server.provider_registry.set_selection(body["providerId"], body["modelId"])
            self._json(HTTPStatus.OK, result)
        except RequestSecurityError as error:
            self._json(error.status, error.document(), error.headers)
        except ProviderRuntimeError as error:
            self._json(error.status, error.document())
        except (KeyError, ValueError, json.JSONDecodeError) as error:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(error)})
        except Exception:
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": "provider selection failed"})

    @staticmethod
    def _story_artifact_options(body: dict[str, Any], include_group: bool = False) -> dict[str, Any]:
        mapping = {
            "decisionState": "decision_state",
            "sourceUnitIds": "source_unit_ids",
            "manuscriptVersionId": "manuscript_version_id",
            "hierarchyProjectionDigest": "hierarchy_projection_digest",
            "storyObjectIds": "story_object_ids",
            "cardRefs": "card_refs",
            "runIds": "run_ids",
            "parentArtifactId": "parent_artifact_id",
            "alternativeArtifactIds": "alternative_artifact_ids",
            "provenance": "provenance",
        }
        if include_group:
            mapping["alternativeGroupKey"] = "alternative_group_key"
        return {
            target: body[source]
            for source, target in mapping.items()
            if source in body
        }

    def _post_project_resource(
        self,
        path: str,
        body: dict[str, Any],
        studio: StoryStudio,
        actor: str,
        distillation: SemanticDistillationService,
    ) -> dict[str, Any]:
        parts = path.strip("/").split("/")
        if len(parts) == 5 and parts[3:5] == ["project-bundles", "export"]:
            unknown = sorted(set(body) - {"scope"})
            if unknown:
                raise ProjectBundleError(
                    "project_bundle_request_invalid",
                    "project bundle export has unsupported fields: " + ", ".join(unknown),
                )
            return inline_project_bundle(studio.db.path, parts[2], body.get("scope", "private"))
        if (
            len(parts) == 6
            and parts[:2] == ["v1", "projects"]
            and parts[3] == "characters"
            and parts[5] == "profile-revisions"
        ):
            allowed = {"expectedRevisionId", "profile"}
            unknown = sorted(set(body) - allowed)
            missing = sorted(allowed - set(body))
            if unknown or missing:
                raise CharacterWorkspaceError(
                    "character_profile_invalid",
                    "character profile revision requires the closed expectedRevisionId and profile contract",
                    details={"unsupportedFields": unknown, "missingFields": missing},
                )
            return CharacterWorkspace(studio.db).append_profile_revision(
                parts[2],
                urllib.parse.unquote(parts[4]),
                body["expectedRevisionId"],
                body["profile"],
                actor_id="requester:authenticated-api",
            )
        if len(parts) >= 4 and parts[3] == "storyboard-workbench":
            return handle_storyboard_workbench_post(
                studio.db,
                parts,
                body,
                actor_id="requester:authenticated-api",
            )
        if len(parts) >= 4 and parts[3] == "media-handoffs":
            return handle_media_handoff_post(
                studio.db,
                parts,
                body,
                actor_id="requester:authenticated-api",
            )
        if (
            len(parts) == 6
            and parts[3] == "opportunities"
            and parts[5] == "transitions"
        ):
            if "actorId" in body:
                raise OpportunityWorkflowError(
                    "opportunity_workflow_authority_invalid",
                    "opportunity actor identity is derived from authenticated API authority",
                    status=403,
                )
            return OpportunityWorkflowStore(studio.db).transition(
                parts[2],
                urllib.parse.unquote(parts[4]),
                body,
                actor_id="requester:authenticated-api",
            )
        if len(parts) == 4 and parts[3] == "continuity-sentinels":
            artifacts = ContentArtifactStore(studio.db)
            branches = BranchDiffStore(studio.db, artifacts)
            return ContinuitySentinelStore(
                studio.db, artifacts, branches, PatchPreviewStore(studio.db, branches)
            ).append(
                parts[2],
                body,
                actor_id="requester:authenticated-api",
            )
        if len(parts) == 4 and parts[3] == "writer-generations":
            if "actorId" in body:
                raise WriterGenerationError(
                    "writer_generation_actor_truth_invalid",
                    "Writer requester identity is derived from authenticated API authority",
                    status=403,
                )
            artifacts = ContentArtifactStore(studio.db)
            branches = BranchDiffStore(studio.db, artifacts)
            return WriterGenerationStore(
                studio.db,
                self.server.provider_registry,
                artifact_store=artifacts,
                branch_store=branches,
                preview_store=PatchPreviewStore(studio.db, branches),
            ).generate(
                parts[2],
                body,
                actor_id="requester:authenticated-api",
            )
        if len(parts) == 4 and parts[3] == "semantic-review":
            if "actorId" in body:
                raise SemanticReviewError(
                    "semantic_review_authority_invalid",
                    "semantic review actor identity is derived from authenticated operator authority",
                    status=403,
                )
            return SemanticReviewWorkbench(studio.db).append_review(
                parts[2],
                body,
                actor_id=REVISION_HUMAN_ACTOR,
            )
        if (
            len(parts) == 5
            and parts[3:] == ["reverse-outline", "plans"]
        ):
            allowed = {
                "actorId", "schemaVersion", "planId", "rationale",
                "expectedManuscriptVersionId", "expectedManuscriptDigest",
                "expectedHierarchyProjectionDigest", "groups",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise ReverseOutlineError(
                    "reverse_outline_input_invalid",
                    "reverse-outline plan request has unsupported fields",
                    status=400,
                    details={"unsupportedFields": unknown},
                )
            request = {key: value for key, value in body.items() if key != "actorId"}
            return ReverseOutlineStore(studio.db).create_plan(
                parts[2],
                request,
                actor_id=actor,
            )
        if (
            len(parts) == 7
            and parts[3] == "reverse-outline"
            and parts[4] == "plans"
            and parts[6] == "events"
        ):
            allowed = {
                "actorId", "schemaVersion", "action",
                "expectedCurrentEventId", "expectedCurrentEventDigest",
                "rationale",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise ReverseOutlineError(
                    "reverse_outline_input_invalid",
                    "reverse-outline plan event request has unsupported fields",
                    status=400,
                    details={"unsupportedFields": unknown},
                )
            request = {key: value for key, value in body.items() if key != "actorId"}
            return plan_action_from_request(
                ReverseOutlineStore(studio.db),
                parts[2],
                urllib.parse.unquote(parts[5]),
                request,
                actor_id=actor,
            )
        if len(parts) >= 4 and parts[3] == "reader-profiles":
            project_id = parts[2]
            store = BlindEvaluationStore(studio.db)
            if len(parts) == 4:
                return create_reader_profile_from_request(store, project_id, body)
            if len(parts) == 6 and parts[5] == "revisions":
                return revise_reader_profile_from_request(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    body,
                )
            raise BlindEvaluationError(
                "blind_evaluation_route_unknown",
                "reader profile mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "blind-evaluations":
            project_id = parts[2]
            store = BlindEvaluationStore(studio.db)
            if len(parts) == 4:
                return create_blind_session_from_request(store, project_id, body)
            if len(parts) == 6 and parts[5] == "results":
                return submit_blind_result_from_request(
                    store,
                    urllib.parse.unquote(parts[4]),
                    body,
                    project_id=project_id,
                )
            if len(parts) == 6 and parts[5] == "seal":
                return seal_blind_session_from_request(
                    store,
                    urllib.parse.unquote(parts[4]),
                    body,
                    project_id=project_id,
                )
            if len(parts) == 6 and parts[5] == "replay":
                if body:
                    raise BlindEvaluationError(
                        "blind_evaluation_input_invalid",
                        "blind evaluation replay requires an empty JSON object",
                        status=400,
                    )
                return scoped_blind_replay(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                )
            raise BlindEvaluationError(
                "blind_evaluation_route_unknown",
                "blind evaluation mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "causality-graphs":
            if len(parts) != 4:
                raise CausalityGraphError(
                    "causality_graph_route_unknown",
                    "causality graph mutation route does not exist",
                    status=404,
                )
            return append_causality_graph_from_request(
                CausalityGraphStore(studio.db),
                parts[2],
                body,
            )
        if len(parts) >= 4 and parts[3] == "temporal-models":
            raise TemporalModelError(
                "temporal_model_route_unknown",
                "temporal model Studio API is read-only; mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "narrative-threads":
            raise NarrativeThreadError(
                "narrative_thread_route_unknown",
                "narrative thread Studio API is read-only; mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "knowledge-models":
            raise KnowledgeStateError(
                "knowledge_state_route_unknown",
                "knowledge-state Studio API is read-only; mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "evidence-anchors":
            project_id = parts[2]
            store = EvidenceAnchorRebaseStore(studio.db)
            if len(parts) == 4:
                return create_anchor_from_request(store, project_id, body)
            if len(parts) == 6 and parts[5] == "rebases":
                return propose_rebase_from_request(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    body,
                )
            if (
                len(parts) == 8
                and parts[5] == "rebases"
                and parts[7] == "reviews"
            ):
                return review_rebase_from_request(
                    store,
                    project_id,
                    urllib.parse.unquote(parts[4]),
                    urllib.parse.unquote(parts[6]),
                    body,
                )
            raise EvidenceAnchorError(
                "evidence_anchor_route_unknown",
                "evidence anchor mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "patch-previews":
            store = PatchPreviewStore(
                studio.db,
                BranchDiffStore(studio.db, ContentArtifactStore(studio.db)),
            )
            if len(parts) == 4:
                return store.create(
                    parts[2],
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            if len(parts) == 6 and parts[5] == "revisions":
                return store.revise(
                    parts[2],
                    urllib.parse.unquote(parts[4]),
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            raise PatchPreviewError(
                "patch_preview_route_unknown",
                "patch preview mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "partial-merge-acceptances":
            store = _partial_merge_acceptance_store(
                studio.db,
                self.server.provider_registry,
            )
            if len(parts) == 6 and parts[5] == "derived-sentinels":
                return store.append_derived_sentinel(
                    parts[2],
                    urllib.parse.unquote(parts[4]),
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            if len(parts) == 6 and parts[4] == "orphans" and parts[5] == "dispositions":
                return store.dispose_orphan(
                    parts[2],
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            raise PartialMergeAcceptanceError(
                "partial_merge_acceptance_route_unknown",
                "partial acceptance mutation route does not exist",
                status=404,
            )
        if len(parts) >= 4 and parts[3] == "partial-merges":
            if len(parts) == 6 and parts[5] == "acceptances":
                return _partial_merge_acceptance_store(
                    studio.db,
                    self.server.provider_registry,
                ).accept(
                    parts[2],
                    urllib.parse.unquote(parts[4]),
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            branches = BranchDiffStore(
                studio.db,
                ContentArtifactStore(studio.db),
            )
            store = PartialMergeStore(
                studio.db,
                branches,
                PatchPreviewStore(studio.db, branches),
            )
            if len(parts) == 4:
                return store.create(
                    parts[2],
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            if len(parts) == 6 and parts[5] == "revisions":
                return store.revise(
                    parts[2],
                    urllib.parse.unquote(parts[4]),
                    body,
                    actor_id=self._authenticated_revision_actor(),
                )
            raise PartialMergeError(
                "partial_merge_route_unknown",
                "partial merge mutation route does not exist",
                status=404,
            )
        if len(parts) == 4 and parts[3] == "revision-branches":
            allowed = {
                "branchId",
                "branchKey",
                "baselineSnapshotReferenceId",
                "expectedHeadVersionId",
                "expectedHeadDigest",
            }
            self._branch_diff_body(
                body,
                allowed,
                allowed,
                "revision branch creation",
            )
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            assert_revision_record_project(
                studio.db,
                "branch",
                body["branchId"],
                parts[2],
            )
            return store.create_branch(
                parts[2],
                body["branchId"],
                body["branchKey"],
                baseline_snapshot_reference_id=body["baselineSnapshotReferenceId"],
                expected_head_version_id=body["expectedHeadVersionId"],
                expected_head_digest=body["expectedHeadDigest"],
                actor_id=self._authenticated_revision_actor(),
            )
        if (
            len(parts) == 6
            and parts[3] == "revision-branches"
            and parts[5] == "diffs"
        ):
            allowed = {
                "diffId",
                "targetSnapshotReferenceId",
                "diffReferenceId",
                "expectedHeadVersionId",
                "expectedHeadDigest",
                "expectedParentDiffId",
                "scope",
                "affectedStoryObjectIds",
                "semanticSummary",
            }
            self._branch_diff_body(
                body,
                allowed,
                allowed,
                "bounded revision diff proposal",
            )
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            if store.get_branch(parts[2], parts[4], include_diffs=False) is None:
                raise BranchDiffError(
                    "branch_diff_branch_unknown",
                    "branch does not belong to the project",
                    status=404,
                )
            assert_revision_record_project(
                studio.db,
                "diff",
                body["diffId"],
                parts[2],
            )
            return store.propose_diff(
                parts[2],
                parts[4],
                body["diffId"],
                target_snapshot_reference_id=body["targetSnapshotReferenceId"],
                diff_reference_id=body["diffReferenceId"],
                expected_head_version_id=body["expectedHeadVersionId"],
                expected_head_digest=body["expectedHeadDigest"],
                expected_parent_diff_id=body["expectedParentDiffId"],
                scope=body["scope"],
                affected_story_object_ids=body["affectedStoryObjectIds"],
                semantic_summary=body["semanticSummary"],
                actor_id=self._authenticated_revision_actor(),
            )
        if len(parts) == 4 and parts[3] == "revision-rollbacks":
            allowed = {
                "rollbackId",
                "targetVersionId",
                "targetSnapshotReferenceId",
                "expectedHeadVersionId",
                "expectedHeadDigest",
                "reason",
            }
            self._branch_diff_body(
                body,
                allowed,
                allowed,
                "rollback proposal",
            )
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            assert_revision_record_project(
                studio.db,
                "rollback",
                body["rollbackId"],
                parts[2],
            )
            return store.propose_rollback(
                parts[2],
                body["rollbackId"],
                body["targetVersionId"],
                target_snapshot_reference_id=body["targetSnapshotReferenceId"],
                expected_head_version_id=body["expectedHeadVersionId"],
                expected_head_digest=body["expectedHeadDigest"],
                reason=body["reason"],
                actor_id=self._authenticated_revision_actor(),
            )
        if len(parts) == 5 and parts[3:] == ["revision-head", "decisions"]:
            allowed = {
                "decisionId",
                "proposalType",
                "proposalId",
                "decision",
                "expectedHeadVersionId",
                "expectedHeadDigest",
                "expectedDecisionId",
                "expectedDecisionDigest",
                "rationale",
            }
            self._branch_diff_body(
                body,
                allowed,
                allowed,
                "accepted-head decision",
                deny_actor_override=True,
            )
            store = BranchDiffStore(studio.db, ContentArtifactStore(studio.db))
            with self.server.revision_decision_lock:
                return decide_revision_head(
                    store,
                    parts[2],
                    body["decisionId"],
                    body["proposalType"],
                    body["proposalId"],
                    body["decision"],
                    expected_head_version_id=body["expectedHeadVersionId"],
                    expected_head_digest=body["expectedHeadDigest"],
                    expected_decision_id=body["expectedDecisionId"],
                    expected_decision_digest=body["expectedDecisionDigest"],
                    rationale=body["rationale"],
                    actor_id=self._authenticated_revision_actor(),
                )
        if (
            len(parts) >= 7
            and parts[3] == "cards"
            and parts[5] == "experience"
        ):
            project_id = parts[2]
            card_id = urllib.parse.unquote(parts[4])
            assert_experience_scope(studio.db, project_id, card_id)
            store = ExperienceStore(studio.db)
            if len(parts) == 7 and parts[6] == "events":
                request = validate_human_experience_request(
                    body,
                    project_id,
                    card_id,
                    operation="append",
                )
                return store.append(request)
            if len(parts) == 7 and parts[6] == "checkpoints":
                if body:
                    raise ExperienceIntegrityError(
                        "experience_input_invalid",
                        "Experience checkpoint requests require an empty body",
                        status=400,
                    )
                return store.checkpoint(
                    project_id,
                    card_id,
                    actor_id=EXPERIENCE_HUMAN_ACTOR,
                )
            if len(parts) == 7 and parts[6] in {"replay", "recover"}:
                cursor = closed_cursor_body(body, f"Experience {parts[6]}")
                if parts[6] == "replay":
                    return store.replay(project_id, card_id, cursor=cursor)
                return store.recover(project_id, card_id, cursor=cursor)
            if (
                len(parts) == 9
                and parts[6] == "events"
                and parts[8] in {"correct", "supersede"}
            ):
                target_event_id = urllib.parse.unquote(parts[7])
                scoped_experience_event(
                    store,
                    project_id,
                    card_id,
                    target_event_id,
                )
                request = validate_human_experience_request(
                    body,
                    project_id,
                    card_id,
                    operation=parts[8],
                    target_event_id=target_event_id,
                )
                return store.append(request)
            raise ExperienceIntegrityError(
                "experience_route_unknown",
                "Experience mutation route does not exist",
                status=404,
            )
        if (
            len(parts) == 5
            and parts[3] == "content-artifacts"
            and parts[4] in {"snapshots", "diffs"}
        ):
            allowed = {
                "actorId", "contentText", "contentBase64", "mediaType", "encoding",
                "ownerType", "ownerId", "relation", "attributes", "referenceId",
                "expectedDigest",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise ArtifactStoreError(
                    "artifact_store_input_invalid",
                    "content-artifact put request has unsupported fields: " + ", ".join(unknown),
                )
            content_fields = [
                field for field in ("contentText", "contentBase64") if field in body
            ]
            if len(content_fields) != 1:
                raise ArtifactStoreError(
                    "artifact_store_input_invalid",
                    "content-artifact put requires exactly one of contentText or contentBase64",
                )
            artifact_kind = (
                "manuscript-snapshot" if parts[4] == "snapshots" else "manuscript-diff"
            )
            options = {
                "artifact_kind": artifact_kind,
                "media_type": body.get(
                    "mediaType",
                    "text/markdown" if artifact_kind == "manuscript-snapshot" else "text/x-diff",
                ),
                "owner_type": body.get("ownerType", "project"),
                "owner_id": body.get("ownerId", parts[2]),
                "relation": body.get(
                    "relation",
                    "snapshot" if artifact_kind == "manuscript-snapshot" else "diff",
                ),
                "attributes": body.get("attributes"),
                "actor_id": actor,
                "reference_id": body.get("referenceId"),
                "expected_digest": body.get("expectedDigest"),
            }
            store = ContentArtifactStore(studio.db)
            if content_fields[0] == "contentText":
                options["encoding"] = body.get("encoding", "utf-8")
                return store.put_text(parts[2], body["contentText"], **options)
            options["encoding"] = body.get("encoding")
            return store.put_bytes(
                parts[2],
                decode_content_artifact_base64(body["contentBase64"], "contentBase64"),
                **options,
            )
        if (
            len(parts) == 6
            and parts[3] == "content-artifacts"
            and parts[5] == "export"
            and parts[4] != "bundles"
        ):
            unknown = sorted(set(body) - {"representation"})
            if unknown:
                raise ArtifactStoreError(
                    "artifact_store_input_invalid",
                    "content-artifact export request has unsupported fields: " + ", ".join(unknown),
                )
            return content_artifact_read_document(
                ContentArtifactStore(studio.db),
                parts[2],
                parts[4],
                body.get("representation", "base64"),
            )
        if (
            len(parts) == 6
            and parts[3:6] == ["content-artifacts", "bundles", "export"]
        ):
            if body:
                raise ArtifactStoreError(
                    "artifact_store_input_invalid",
                    "content-artifact bundle export request does not accept fields",
                )
            return inline_content_artifact_bundle(
                ContentArtifactStore(studio.db),
                parts[2],
            )
        if (
            len(parts) == 6
            and parts[3:6] == ["content-artifacts", "bundles", "restore"]
        ):
            unknown = sorted(set(body) - {"actorId", "bundleBase64"})
            if unknown:
                raise ArtifactStoreError(
                    "artifact_store_input_invalid",
                    "content-artifact bundle restore request has unsupported fields: " + ", ".join(unknown),
                )
            bundle_bytes = decode_content_artifact_base64(
                body.get("bundleBase64"),
                "bundleBase64",
            )
            with tempfile.TemporaryDirectory(prefix="hapa-artifact-restore-") as directory:
                bundle_path = Path(directory) / "project-artifacts.hapa.zip"
                bundle_path.write_bytes(bundle_bytes)
                return ContentArtifactStore(studio.db).restore_bundle(
                    bundle_path,
                    project_id=parts[2],
                    actor_id=actor,
                )
        if len(parts) == 4 and parts[3] == "semantic-distillation-incremental-runs":
            unknown = sorted(set(body) - {
                "actorId", "manuscriptVersionId", "baseManuscriptVersionId", "unitType",
            })
            if unknown:
                raise ValueError(
                    "incremental semantic-distillation request has unsupported fields: "
                    + ", ".join(unknown)
                )
            return distillation.run_incremental(
                parts[2],
                body.get("manuscriptVersionId"),
                base_manuscript_version_id=body.get("baseManuscriptVersionId"),
                unit_type=body.get("unitType", "scene"),
                actor_id=actor,
            )
        if (
            len(parts) == 5
            and parts[3:] == ["semantic-distillation-incremental-runs", "recover"]
        ):
            unknown = sorted(set(body) - {"actorId"})
            if unknown:
                raise ValueError(
                    "incremental semantic-distillation recovery request has unsupported fields: "
                    + ", ".join(unknown)
                )
            return studio.semantic_distillations.recover_incremental_runs(parts[2])
        if (
            len(parts) == 6
            and parts[3] == "semantic-distillation-incremental-runs"
            and parts[5] == "replay"
        ):
            unknown = sorted(set(body) - {"actorId"})
            if unknown:
                raise ValueError(
                    "incremental semantic-distillation replay request has unsupported fields: "
                    + ", ".join(unknown)
                )
            stored = studio.semantic_distillations.get_incremental_run(parts[4])
            if not stored or stored["run"]["projectId"] != parts[2]:
                raise KeyError(parts[4])
            return studio.semantic_distillations.replay_incremental_run(parts[4])
        if len(parts) == 4 and parts[3] == "semantic-distillations":
            unknown = sorted(set(body) - {
                "actorId", "hierarchyUnitId", "manuscriptVersionId", "unitType",
            })
            if unknown:
                raise ValueError(
                    "semantic distillation request has unsupported fields: "
                    + ", ".join(unknown)
                )
            return distillation.run_unit(
                parts[2],
                hierarchy_unit_id=body.get("hierarchyUnitId"),
                manuscript_version_id=body.get("manuscriptVersionId"),
                unit_type=body.get("unitType", "scene"),
                actor_id=actor,
            )
        if len(parts) == 5 and parts[3:] == ["semantic-distillations", "recover"]:
            unknown = sorted(set(body) - {"actorId"})
            if unknown:
                raise ValueError(
                    "semantic distillation recovery request has unsupported fields: "
                    + ", ".join(unknown)
                )
            return studio.recover_semantic_distillations(parts[2])
        if len(parts) == 6 and parts[3] == "semantic-candidates" and parts[5] == "review":
            unknown = sorted(set(body) - {
                "actorId", "decision", "rationale", "expectedDecisionId",
            })
            if unknown:
                raise ValueError(
                    "semantic candidate review request has unsupported fields: "
                    + ", ".join(unknown)
                )
            return studio.review_semantic_candidate(
                parts[2],
                parts[4],
                body["decision"],
                body["rationale"],
                actor,
                body.get("expectedDecisionId"),
            )
        if len(parts) == 6 and parts[3] == "semantic-distillation-batches" and parts[5] == "replay":
            unknown = sorted(set(body) - {"actorId"})
            if unknown:
                raise ValueError(
                    "semantic distillation replay request has unsupported fields: "
                    + ", ".join(unknown)
                )
            stored = studio.semantic_distillations.get_batch(parts[4], include_payload=False)
            if not stored or stored["projectId"] != parts[2]:
                raise KeyError(parts[4])
            return studio.replay_semantic_distillation(parts[4])
        if len(parts) == 4 and parts[3] in {"card-answer-plan", "card-answers"}:
            allowed = {
                "actorId", "manuscriptVersionId", "hierarchyUnitIds", "cardsPerRequest",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise CardAnswerError(
                    "Card-answer request has unsupported fields: " + ", ".join(unknown)
                )
            service = CardAnswerService(studio.db, self.server.provider_registry)
            options = {
                "manuscript_version_id": body.get("manuscriptVersionId"),
                "hierarchy_unit_ids": body.get("hierarchyUnitIds"),
                "cards_per_request": body.get("cardsPerRequest", 20),
            }
            if parts[3] == "card-answer-plan":
                return service.plan(parts[2], **options)
            return service.run(parts[2], actor_id=actor, **options)
        if len(parts) == 4 and parts[3] == "storyboard-generations":
            allowed = {
                "actorId", "generationKey", "sourceUnitIds",
                "semanticCandidateRevisionIds", "cardProtocolRunIds",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise StoryboardGenerationError(
                    "storyboard generation request has unsupported fields: " + ", ".join(unknown)
                )
            return StoryboardGenerationService(
                studio.db,
                self.server.provider_registry,
            ).generate(
                parts[2],
                generation_key=body["generationKey"],
                source_unit_ids=body["sourceUnitIds"],
                semantic_candidate_revision_ids=body["semanticCandidateRevisionIds"],
                card_protocol_run_ids=body["cardProtocolRunIds"],
            )
        if len(parts) >= 5 and parts[3] == "revision-passes":
            service = RevisionPassService(studio.db)
            action = parts[4]
            if action == "start" and len(parts) == 5:
                unknown = sorted(set(body) - {"actorId", "initialPassId"})
                if unknown:
                    raise RevisionPassStoreError(
                        "revision_pass_service_input_invalid",
                        "revision-pass start has unsupported fields: " + ", ".join(unknown),
                        status=400,
                    )
                return service.start(
                    parts[2],
                    initial_pass_id=body.get("initialPassId", "macro-architecture"),
                    actor_id=actor,
                )
            if action == "transition" and len(parts) == 5:
                unknown = sorted(set(body) - {
                    "actorId", "toPassId", "expectedTransitionId", "reason", "rebase",
                })
                if unknown:
                    raise RevisionPassStoreError(
                        "revision_pass_service_input_invalid",
                        "revision-pass transition has unsupported fields: " + ", ".join(unknown),
                        status=400,
                    )
                return service.move(
                    parts[2],
                    body["toPassId"],
                    expected_transition_id=body["expectedTransitionId"],
                    reason=body["reason"],
                    rebase=bool(body.get("rebase", False)),
                    actor_id=actor,
                )
            if action == "evaluations" and len(parts) == 5:
                request = {key: value for key, value in body.items() if key != "actorId"}
                return service.evaluate(parts[2], request, actor_id=actor)
            if action == "recover" and len(parts) == 5:
                unknown = sorted(set(body) - {"actorId"})
                if unknown:
                    raise RevisionPassStoreError(
                        "revision_pass_service_input_invalid",
                        "revision-pass recovery has unsupported fields: " + ", ".join(unknown),
                        status=400,
                    )
                return service.recover(parts[2])
            if action == "evaluations" and len(parts) == 7 and parts[6] == "replay":
                unknown = sorted(set(body) - {"actorId"})
                if unknown:
                    raise RevisionPassStoreError(
                        "revision_pass_service_input_invalid",
                        "revision-pass replay has unsupported fields: " + ", ".join(unknown),
                        status=400,
                    )
                return service.replay(parts[2], parts[5])
            raise RevisionPassStoreError(
                "revision_pass_service_input_invalid",
                "revision-pass operation route is incomplete",
                status=400,
            )
        if len(parts) == 4 and parts[3] == "story-artifacts":
            allowed = {
                "actorId", "artifactType", "stableKey", "payload", "decisionState",
                "sourceUnitIds", "manuscriptVersionId", "hierarchyProjectionDigest",
                "storyObjectIds", "cardRefs", "runIds", "parentArtifactId",
                "alternativeArtifactIds", "alternativeGroupKey", "provenance",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise StoryboardError(
                    "story artifact create request has unsupported fields: " + ", ".join(unknown)
                )
            return studio.create_story_artifact(
                parts[2],
                body["artifactType"],
                body["stableKey"],
                body["payload"],
                actor_id=actor,
                **self._story_artifact_options(body, include_group=True),
            )
        if len(parts) == 5 and parts[3:] == ["story-artifacts", "recover"]:
            unknown = sorted(set(body) - {"actorId", "repair"})
            if unknown:
                raise StoryboardError(
                    "story artifact recovery request has unsupported fields: " + ", ".join(unknown)
                )
            return studio.recover_storyboard_store(
                parts[2], bool(body.get("repair", False)), actor
            )
        if len(parts) == 6 and parts[3] == "story-artifacts" and parts[5] == "revisions":
            allowed = {
                "actorId", "expectedParentRevisionId", "payload", "decisionState",
                "sourceUnitIds", "manuscriptVersionId", "hierarchyProjectionDigest",
                "storyObjectIds", "cardRefs", "runIds", "parentArtifactId",
                "alternativeArtifactIds", "provenance",
            }
            unknown = sorted(set(body) - allowed)
            if unknown:
                raise StoryboardError(
                    "story artifact revision request has unsupported fields: " + ", ".join(unknown)
                )
            return studio.revise_story_artifact(
                parts[2],
                parts[4],
                body["expectedParentRevisionId"],
                actor_id=actor,
                payload=body.get("payload"),
                **self._story_artifact_options(body),
            )
        if len(parts) != 4:
            raise ValueError("project operation route is incomplete")
        project_id, operation = parts[2], parts[3]
        if operation == "ingest":
            if set(body) != {"content", "sourceName"}:
                raise RequestSecurityError(
                    HTTPStatus.BAD_REQUEST,
                    "ingest_request_invalid",
                    "manuscript ingest accepts only content and one source base name",
                )
            if not isinstance(body["content"], str):
                raise RequestSecurityError(
                    HTTPStatus.BAD_REQUEST,
                    "ingest_request_invalid",
                    "manuscript content must be UTF-8 text",
                )
            try:
                source_name = validate_source_name(body["sourceName"])
                encoded_content = body["content"].encode("utf-8", errors="strict")
            except (ValueError, UnicodeEncodeError) as error:
                raise RequestSecurityError(
                    HTTPStatus.BAD_REQUEST,
                    "ingest_source_invalid",
                    "manuscript content and sourceName must match the closed upload contract",
                ) from error
            if not body["content"].strip():
                raise RequestSecurityError(
                    HTTPStatus.BAD_REQUEST,
                    "ingest_content_invalid",
                    "manuscript content must not be empty",
                )
            if len(encoded_content) > MAX_INGEST_BYTES:
                raise RequestSecurityError(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    "ingest_content_too_large",
                    "manuscript content exceeds the bounded upload limit",
                )
            return studio.ingest_text(
                project_id,
                body["content"],
                source_name,
                actor_id="requester:authenticated-api",
            )
        if operation == "distill":
            return studio.distill(project_id, body.get("manuscriptVersionId"), actor)
        if operation == "hierarchy-corrections":
            return studio.correct_hierarchy(project_id, body, actor)
        if operation == "constitution":
            return studio.update_constitution(project_id, body.get("patch", {}), actor)
        raise ValueError(f"unknown project operation: {operation}")


def serve(host: str = "127.0.0.1", port: int = 8800, db_path: str | Path | None = None, token: str | None = None) -> None:
    effective_token = token or ensure_token()
    security = server_security_configuration(host, port, effective_token)
    server = WisdomHTTPServer(
        (host, port),
        db_path=db_path,
        token=effective_token,
        security_config=security,
    )
    if not security.loopback:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            context.load_cert_chain(
                certfile=str(security.tls_certificate),
                keyfile=str(security.tls_key),
            )
            server.socket = context.wrap_socket(server.socket, server_side=True)
        except Exception as error:
            server.server_close()
            raise ValueError("secure non-loopback TLS configuration could not be loaded") from None
    origin = security.public_origin.rstrip("/")
    print(json.dumps({"ok": True, "nodeId": "hapa-wisdom-studio", "ui": origin + "/", "health": origin + "/health", "transport": "https" if not security.loopback else "loopback-http"}))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
