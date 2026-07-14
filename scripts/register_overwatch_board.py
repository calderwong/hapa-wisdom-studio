#!/usr/bin/env python3
"""Create the canonical append-only Hapa Wisdom Studio board exactly once."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path


BOARD_ROOT = Path("/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban")
PROJECT_ID = "hapa-app-hapa-wisdom-studio"
APP_ROOT = Path("/Users/calderwong/Desktop/hapa-wisdom-studio")


def task(task_id, title, lane, owner, priority, column="backlog", depends=None, acceptance=None, description=None):
    return {
        "taskId": task_id,
        "title": title,
        "description": description or title,
        "column": column,
        "owner": owner,
        "priority": priority,
        "node": "hapa-wisdom-studio",
        "lane": lane,
        "tags": [lane.lower().replace(" ", "-"), "writers-studio"],
        "dependsOn": depends or [],
        "acceptance": acceptance or ["Source or implementation evidence is linked", "UI/API/CLI parity is verified where applicable", "Append-only writeback records the outcome"],
    }


TASKS = [
    task("wis-000-source-audit", "Review every boba-tea-strum-set source", "Research", "Blue", "P0", "done", acceptance=["All nine files reviewed", "Duplicate report identified by digest", "Catalog and framework defects documented"]),
    task("wis-001-app-scaffold", "Create standard Hapa Wisdom Studio node", "Foundation", "Blue", "P0", "done", ["wis-000-source-audit"], acceptance=["README and AGENTS exist", "hapa-node manifest exists", "Loopback runtime and launcher exist"]),
    task("wis-002-card-context-transaction-schemas", "Define Wisdom Card, Context Packet, and Revision Transaction schemas", "Schema", "Blue", "P0", "done", ["wis-000-source-audit"], acceptance=["Three JSON schemas parse", "Definitions preserve provenance and append-only revision IDs", "Transactions cap active Cards at three"]),
    task("wis-003-import-160-cards", "Import and validate all 160 Wisdom Cards", "Cards", "Blue", "P0", "done", ["wis-002-card-context-transaction-schemas"], acceptance=["160 cards import", "Second import is idempotent", "All dependency targets resolve"]),
    task("wis-004-append-only-store", "Implement projects, manuscripts, story objects, runs, proposals, and Experience store", "Data", "Blue", "P0", "done", ["wis-002-card-context-transaction-schemas"], acceptance=["SQLite schema initializes", "Revisions and Experience append", "Current state is a projection"]),
    task("wis-005-shared-feature-spine", "Implement shared UI/API/CLI feature spine", "Interfaces", "Green", "P0", "done", ["wis-004-append-only-store"], acceptance=["Health/capabilities available", "Core commands emit JSON", "Browser uses authenticated same-origin routes"]),
    task("wis-006-ingest-distill-mvp", "Implement text ingestion and truth-labeled first-pass distillation", "Ingestion", "Blue", "P0", "done", ["wis-004-append-only-store"], acceptance=["Markdown/text imports as stable units", "Scenes and candidate Characters/Plot/Timeline appear", "All 160 Card answer candidates are created"]),
    task("wis-007-avatar-council-mvp", "Implement 1–3 Card Avatar Council and revision transactions", "Agents", "Red", "P0", "done", ["wis-003-import-160-cards", "wis-006-ingest-distill-mvp"], acceptance=["Primary/Companion/Sentinel route", "Card runs are sealed per advocate", "One atomic transaction and proposal are recorded"]),
    task("wis-008-mvp-verification", "Verify core, API auth, schemas, CLI smoke, and UI syntax", "Verification", "Overwatch", "P0", "done", ["wis-005-shared-feature-spine", "wis-007-avatar-council-mvp"], acceptance=["Unit/API tests pass", "160-card end-to-end smoke passes", "JSON and JavaScript syntax checks pass"]),
    task("wis-009-hapa-registration", "Register runtime, front door, wiki, capabilities, launcher, and board", "Registration", "QuestKeeper", "P0", "done", ["wis-008-mvp-verification"], acceptance=["Canonical node registry entry exists", "Front-door and Wiki entries exist", "Quest Keeper can project this board"]),

    task("wis-010-source-registry", "Repair S1–S6 source registry and opaque citation provenance", "Provenance", "Blue", "P0", "ready", ["wis-000-source-audit"], acceptance=["S1–S6 have title, author, date, URI/path, version, and digest", "Every Card source section uses a stable locator", "Unresolved citations remain truth-labeled"]),
    task("wis-011-tag-registry", "Canonicalize 387 tags and aliases", "Taxonomy", "Blue", "P1", "ready", ["wis-003-import-160-cards"], acceptance=["Plural/casing/acronym aliases resolve", "Original tag text remains recoverable", "Search facets use canonical IDs"]),
    task("wis-012-subdeck-taxonomy", "Consolidate 140 subdecks into navigable learning families", "Taxonomy", "Green", "P1", "backlog", ["wis-011-tag-registry"], acceptance=["Every Card maps to a stable family", "Singleton intent is preserved through aliases", "Library can browse progressive depth"]),
    task("wis-013-activation-bundles", "Recover and register the claimed 26 activation bundles", "Routing", "Red", "P0", "ready", ["wis-003-import-160-cards"], acceptance=["Exactly 26 source-backed bundles or an explicit corrected count", "Bundle membership and role eligibility are machine-readable", "Router tests cover bundle retrieval"]),
    task("wis-014-dependency-classification", "Classify all 278 Card relationships by semantic edge type", "Routing", "Blue", "P0", "ready", ["wis-003-import-160-cards"], acceptance=["All 26 cyclic components reviewed", "Requires/precheck/informs/protects/related/reciprocal are distinguished", "Rationale and curator are recorded"]),
    task("wis-015-requires-dag", "Enforce an acyclic hard-requires graph", "Routing", "Overwatch", "P0", "backlog", ["wis-014-dependency-classification"], acceptance=["Requires subset has zero cycles", "Other relationship types remain retrievable", "Dependency gate cannot deadlock"]),
    task("wis-016-card-output-contracts", "Add per-Card preserve and success-test templates", "Cards", "Blue", "P1", "backlog", ["wis-010-source-registry", "wis-012-subdeck-taxonomy"], acceptance=["Generic repeated artifact prose becomes a versioned output contract", "Every Card emits preserve and success-test fields", "Prior v0.1 revision remains available"]),
    task("wis-017-card-governance", "Add Card semver, status, approval, supersession, and retirement governance", "Cards", "Human", "P1", "backlog", ["wis-016-card-output-contracts"], acceptance=["Definition changes cite cases", "Human approval is explicit", "Retired cards remain queryable"]),
    task("wis-018-schema-anvil-conformance", "Validate Wisdom envelopes through Hapa Anvil", "Integration", "Blue", "P1", "backlog", ["wis-017-card-governance"], acceptance=["Export is reversible", "Anvil dry-run never mutates the origin", "Forge provenance returns to the Card revision"]),
    task("wis-019-overwind-origin-outbox", "Publish acknowledged Card events to Overwind", "Integration", "Overwatch", "P0", "backlog", ["wis-020-experience-integrity", "wis-018-schema-anvil-conformance"], acceptance=["Transactional origin outbox exists", "Durable acknowledgement/watermark is stored", "Offline/degraded state is visible"]),
    task("wis-020-experience-integrity", "Add hash-linked Experience correction and supersession semantics", "Experience", "Blue", "P0", "ready", ["wis-004-append-only-store"], acceptance=["Events support corrects/supersedes without rewrite", "Card health rebuild is deterministic", "Tamper/cursor validation is tested"]),
    task("wis-021-artifact-store", "Move large manuscript snapshots and diffs to content-addressed artifacts", "Scale", "Red", "P0", "ready", ["wis-004-append-only-store"], acceptance=["Card events contain refs, not full novels", "Artifacts deduplicate by digest", "Backup/restore retains every reference"]),
    task("wis-022-evidence-anchor-rebase", "Implement version-specific evidence anchors and safe rebase", "Scale", "Blue", "P0", "backlog", ["wis-021-artifact-store"], acceptance=["Anchor stores version/unit/offset/quote hash", "Changed spans are detected", "Uncertain rebases require review"]),

    task("wis-030-format-adapters", "Add DOCX, EPUB, Fountain, FDX, and Scrivener import adapters", "Ingestion", "Red", "P1", "backlog", ["wis-021-artifact-store"], acceptance=["Imports preserve headings and source identity", "Unsupported constructs are reported", "No source file is rewritten"]),
    task("wis-031-hierarchy-parser", "Distill book/part/chapter/scene/beat/span hierarchy", "Ingestion", "Blue", "P0", "ready", ["wis-006-ingest-distill-mvp"], acceptance=["Stable hierarchical IDs survive unchanged re-import", "Manual split/merge corrections append", "Boundary manifests are inspectable"]),
    task("wis-032-incremental-distill", "Recompute only changed units and dependency neighborhoods", "Scale", "Red", "P0", "backlog", ["wis-022-evidence-anchor-rebase", "wis-031-hierarchy-parser"], acceptance=["Unchanged unit digests reuse prior results", "Affected views update consistently", "150k-word benchmark is bounded"]),
    task("wis-033-model-distiller", "Add evidence-constrained Avatar/model distillation provider", "Agents", "Red", "P0", "backlog", ["wis-092-provider-contract", "wis-031-hierarchy-parser"], acceptance=["Every claim cites source spans", "Model/provider version is recorded", "Human review queue separates candidates from canon"]),
    task("wis-034-coreference", "Resolve character aliases and pronoun/coreference candidates", "Characters", "Blue", "P1", "backlog", ["wis-033-model-distiller"], acceptance=["Alias merges are reversible", "Uncertain collisions stay separate", "Evidence spans support each link"]),
    task("wis-035-dialogue-extraction", "Extract dialogue, speaker candidates, subtext, and status moves", "Characters", "Green", "P1", "backlog", ["wis-034-coreference"], acceptance=["Dialogue remains linked to source spans", "Speaker uncertainty is visible", "Character voice views update incrementally"]),
    task("wis-036-entity-review", "Build human review queue for named entities and story-object identity", "Ingestion", "Green", "P0", "backlog", ["wis-031-hierarchy-parser"], acceptance=["Accept/reject/merge/split actions append", "Bulk review never hides low confidence", "Canon promotion is explicit"]),
    task("wis-037-knowledge-belief-state", "Track per-character knowledge, belief, secrets, lies, and memory", "Characters", "Blue", "P0", "backlog", ["wis-034-coreference", "wis-040-time-model"], acceptance=["State is versioned per scene/event", "POV access and dramatic irony are queryable", "Contradictions create tickets"]),
    task("wis-038-promises-mice", "Distill promises, questions, M.I.C.E. threads, and closure order", "Narrative", "Blue", "P0", "backlog", ["wis-033-model-distiller"], acceptance=["Open/progress/payoff states link to scenes", "Hybrid threads are allowed", "Dormant/false/scale-mismatch alerts cite evidence"]),
    task("wis-039-causality-graph", "Build cause/decision/constraint/consequence plot graph", "Narrative", "Blue", "P0", "backlog", ["wis-033-model-distiller"], acceptance=["And-then joins are distinguishable", "Broken propagation cites first weak link", "Graph and manuscript selections synchronize"]),
    task("wis-040-time-model", "Separate chronology, discourse order, duration, and frequency", "Timeline", "Blue", "P0", "backlog", ["wis-031-hierarchy-parser"], acceptance=["Story and discourse timelines coexist", "Flashback/ellipsis/repetition are explicit", "Conflicts create reviewable tickets"]),
    task("wis-041-world-systems", "Distill places, factions, institutions, rules, stocks, flows, feedback, and delays", "World", "Green", "P1", "backlog", ["wis-033-model-distiller", "wis-040-time-model"], acceptance=["World claims cite prose/research", "System edges carry polarity/assumptions", "Decorative versus structural relevance is visible"]),
    task("wis-042-genre-contract", "Model genre promises, transformations, dangers, and subversions", "Genre", "Blue", "P1", "backlog", ["wis-013-activation-bundles"], acceptance=["Contracts are project/version specific", "Subversion is not treated as failure", "Reader expectation evidence is explicit"]),
    task("wis-043-reader-effects", "Model intended inference, curiosity, emotion, orientation, and moral judgment", "Reader", "Green", "P1", "backlog", ["wis-033-model-distiller", "wis-042-genre-contract"], acceptance=["Targets separate author intent from reader observation", "Audience profiles are versioned", "No empathy/lie-detection overclaiming"]),
    task("wis-044-continuity-engine", "Detect canon, inventory, injury, ability, relationship, and world-rule drift", "Continuity", "Green", "P0", "backlog", ["wis-037-knowledge-belief-state", "wis-041-world-systems"], acceptance=["Every defect cites conflicting spans", "Intentional contradiction can be resolved", "Accepted fixes update dependent state"]),

    task("wis-050-character-engine-ui", "Build full Character engine and arc workspace", "UI", "Green", "P1", "backlog", ["wis-034-coreference", "wis-037-knowledge-belief-state"], acceptance=["Goals/needs/fears/identity/coping/arc are editable", "Source and revision history stay visible", "Relationship and knowledge views cross-link"]),
    task("wis-051-relationship-network", "Build relationship, status, obligation, and attachment network", "UI", "Green", "P1", "backlog", ["wis-050-character-engine-ui"], acceptance=["Edges are time/version aware", "Perspective-specific beliefs are supported", "Graph remains keyboard navigable"]),
    task("wis-052-reverse-outline-board", "Build draggable reverse-outline Scene Board", "UI", "Green", "P0", "backlog", ["wis-031-hierarchy-parser"], acceptance=["Goal/conflict/change/residue and yield are visible", "Reorder creates a proposal, not a silent edit", "Plain manuscript remains synchronized"]),
    task("wis-053-plot-causality-ui", "Render causal plot, arc, and subplot braid views", "UI", "Green", "P1", "backlog", ["wis-039-causality-graph"], acceptance=["Cause and sequence-only edges differ visually", "Selecting a node reveals spans and Cards", "Large graphs remain usable"]),
    task("wis-054-timeline-ui", "Render chronology, discourse time, and event dependencies", "UI", "Green", "P1", "backlog", ["wis-040-time-model"], acceptance=["Multiple timescales are filterable", "Character/world histories overlay", "Contradictions are inspectable"]),
    task("wis-055-promise-thread-ui", "Build promise and M.I.C.E. thread ledger", "UI", "Green", "P1", "backlog", ["wis-038-promises-mice"], acceptance=["Open/progress/payoff/closure order are clear", "Nested and braided threads are supported", "Dormant threads link to tickets"]),
    task("wis-056-pov-knowledge-matrix", "Build narrator, focalizer, knowledge, and uncertainty matrix", "UI", "Green", "P1", "backlog", ["wis-037-knowledge-belief-state"], acceptance=["Narrator and perceiver are separate", "POV slips are evidence-backed candidates", "Strategic withholding is protected"]),
    task("wis-057-world-model-ui", "Render world graph, causal loops, stock-flow, and mental models", "UI", "Green", "P2", "backlog", ["wis-041-world-systems"], acceptance=["One canonical model renders multiple projections", "Internal/external mental models differ", "Scenario outputs remain truth-labeled"]),
    task("wis-058-map-travel-ui", "Add map, border, travel-time, resource, and pressure views", "UI", "Green", "P2", "backlog", ["wis-057-world-model-ui"], acceptance=["Map facts cite sources", "Travel constraints connect to events", "Missing geometry does not invent certainty"]),
    task("wis-059-diagnostic-heatmaps", "Render pacing, attention, emotion, cognitive load, voice, and continuity heatmaps", "UI", "Green", "P1", "backlog", ["wis-043-reader-effects", "wis-044-continuity-engine"], acceptance=["Metrics show caveats and confidence", "Genre-sensitive baselines apply", "Heatmaps link to exact spans"]),
    task("wis-060-answer-coverage", "Build all-Card answer, unknown, conflict, and coverage-debt dashboard", "UI", "Green", "P0", "backlog", ["wis-013-activation-bundles", "wis-033-model-distiller"], acceptance=["Every Card has answer status", "Unknown is first-class", "Coverage debt drives exploration without displacing urgent defects"]),

    task("wis-070-revision-pass-gates", "Enforce macro-to-micro revision pass gates", "Revision", "Overwatch", "P0", "ready", ["wis-007-avatar-council-mvp"], acceptance=["Current pass controls allowed operations", "Lower-level suggestions are deferred", "Exceptions are explicit experiments"]),
    task("wis-071-opportunity-workflow", "Implement Observed→Eligible→Queued→Active→Trial→Validated workflow", "Revision", "Overwatch", "P0", "backlog", ["wis-070-revision-pass-gates", "wis-015-requires-dag"], acceptance=["One active transaction per unit", "Dependencies and author priority select next work", "Rejected/blocked/deferred histories persist"]),
    task("wis-072-branch-diff", "Add branch, semantic diff, rollback, and accepted-head controls", "Revision", "Red", "P0", "backlog", ["wis-021-artifact-store"], acceptance=["Baseline stays immutable", "Changed spans and affected objects are listed", "Rollback creates an explicit decision"]),
    task("wis-073-patch-preview", "Preview modular prose and story-state patch impact", "Revision", "Green", "P0", "backlog", ["wis-072-branch-diff", "wis-044-continuity-engine"], acceptance=["Impacted characters/scenes/threads/world state are shown", "Forbidden operations are blocked", "Human can edit proposal before trial"]),
    task("wis-074-partial-merge", "Support partial acceptance without losing proposal lineage", "Revision", "Red", "P1", "backlog", ["wis-073-patch-preview"], acceptance=["Accepted and discarded spans are explicit", "Transaction remains causally interpretable", "Follow-up tickets are bounded"]),
    task("wis-075-blind-evaluation", "Implement randomized before/after blind evaluation", "Evaluation", "Red", "P0", "backlog", ["wis-072-branch-diff", "wis-092-provider-contract"], acceptance=["Version labels and advocate preference are hidden", "Audience-matched profiles participate", "Primary/Companion/Sentinel and holistic results are stored"]),
    task("wis-076-reader-profiles", "Create versioned audience-matched reader profiles", "Evaluation", "Human", "P1", "backlog", ["wis-043-reader-effects"], acceptance=["Profiles record genre/cadence/preferences without stereotypes", "Human approval controls project use", "Calibration cases are retained"]),
    task("wis-077-acceptance-gate", "Compute Net Revision Value and explicit acceptance outcomes", "Evaluation", "Overwatch", "P0", "backlog", ["wis-075-blind-evaluation", "wis-076-reader-profiles"], acceptance=["Primary must improve", "Sentinel/continuity/constitution gates apply", "Override rationale becomes policy memory"]),
    task("wis-078-card-health", "Project trigger precision, confirmation, success, gain, regression, calibration, redundancy, and cost", "Experience", "Blue", "P1", "backlog", ["wis-020-experience-integrity", "wis-077-acceptance-gate"], acceptance=["Metrics rebuild from events", "Peer-set minimum/shrinkage rules apply", "Card revision health remains distinguishable"]),
    task("wis-079-team-policy-memory", "Learn agent calibration, author-protected patterns, routing weights, and failure modes", "Experience", "Blue", "P1", "backlog", ["wis-078-card-health"], acceptance=["Learned policy cites cases", "Project/author scope is explicit", "Operators can inspect and reset projections"]),
    task("wis-080-escalation-stop-rules", "Automate escalation, rotation, and stable-at-scale recommendations", "Revision", "Overwatch", "P1", "backlog", ["wis-071-opportunity-workflow", "wis-078-card-health"], acceptance=["Repeated local failure escalates", "Three consecutive Primaries trigger rotation", "No-card/stable outcomes are valid"]),

    task("wis-090-agent-registry", "Resolve Avatar identity and capabilities from Hapa Agent Registry", "Agents", "Red", "P1", "ready", ["wis-007-avatar-council-mvp"], acceptance=["Offline fallback remains honest", "Actor and role are distinct", "Capabilities and authority are recorded per run"]),
    task("wis-091-local-inference", "Connect LLaDA/MLX local inference for bounded Card work", "Agents", "Red", "P0", "backlog", ["wis-092-provider-contract"], acceptance=["Loopback/auth boundaries are respected", "Model context is bounded and versioned", "Offline mode remains functional"]),
    task("wis-092-provider-contract", "Define provider-neutral Avatar request/response schema", "Agents", "Blue", "P0", "ready", ["wis-002-card-context-transaction-schemas"], acceptance=["Evidence/counterevidence/confidence/action/preserve/success test required", "Model/prompt/tool versions recorded", "Provider cannot mutate accepted head"]),
    task("wis-093-parallel-advocates", "Run independent Card Advocates concurrently and seal outputs", "Agents", "Red", "P0", "backlog", ["wis-092-provider-contract", "wis-090-agent-registry"], acceptance=["Advocates cannot see peers before seal", "Failures/timeouts stay visible", "No more than three Cards activate"]),
    task("wis-094-separation-of-duty", "Enforce diagnose/architect/implement/evaluate role separation", "Governance", "Overwatch", "P0", "backlog", ["wis-093-parallel-advocates"], acceptance=["Same actor cannot silently self-certify", "Compact deployments disclose combined roles", "Macro changes require human authority"]),
    task("wis-095-dissent-synthesis", "Show scope, goal, evidence, mechanism, and true-tradeoff disagreements", "Agents", "Green", "P1", "backlog", ["wis-093-parallel-advocates"], acceptance=["Conflicts are classified, not averaged", "Tradeoffs route to Creative Director", "Cheaper discriminating experiments are suggested"]),
    task("wis-096-writer-generation", "Generate bounded prose variants from accepted transactions", "Agents", "Red", "P0", "backlog", ["wis-094-separation-of-duty", "wis-073-patch-preview"], acceptance=["Only allowed spans/operations change", "Invariants and intentional ambiguity are preserved", "Generation creates a branch, never an implicit merge"]),
    task("wis-097-continuity-sentinel", "Run post-generation state propagation and Sentinel checks", "Agents", "Green", "P0", "backlog", ["wis-096-writer-generation", "wis-044-continuity-engine"], acceptance=["Character/world/timeline/open-loop changes are proposed", "Sentinel thresholds gate acceptance", "New critical defects block merge"]),
    task("wis-098-cultural-ethics-agent", "Add source-aware cultural and ethical review Avatar", "Governance", "Human", "P1", "backlog", ["wis-010-source-registry", "wis-092-provider-contract"], acceptance=["Attribution/permission/harm assumptions are explicit", "Communities are not reduced to single causes", "Human authority handles tradeoffs"]),
    task("wis-099-agent-telemetry", "Track model cost, latency, context, calibration, and regression", "Telemetry", "Red", "P2", "backlog", ["wis-093-parallel-advocates"], acceptance=["No prompt/source secrets leak", "Cost-to-gain is project scoped", "Slow/offline/degraded states are visible"]),
    task("wis-100-tool-authority", "Add per-role tool and mutation authority policies", "Security", "Overwatch", "P0", "backlog", ["wis-094-separation-of-duty"], acceptance=["Read, propose, branch, merge, publish authorities differ", "Every authority-crossing action is logged", "External writes require explicit scope"]),

    task("wis-110-anvil-adapter", "Round-trip Card standards and forge previews with Anvil", "Hapa", "Blue", "P1", "backlog", ["wis-018-schema-anvil-conformance"], acceptance=["Dry-run/apply distinction preserved", "Origin remains writer", "Forge artifacts return with provenance"]),
    task("wis-111-overwind-query", "Use Overwind for Card search, history, lineage, comments, and subscriptions", "Hapa", "Blue", "P1", "backlog", ["wis-019-overwind-origin-outbox"], acceptance=["Acknowledged subscriber truth shown", "Stale/offline cursors are visible", "Local origin can rebuild subscriber projections"]),
    task("wis-112-lore-promotion", "Promote approved writing lessons to Hapa Lore", "Hapa", "Human", "P2", "backlog", ["wis-020-experience-integrity"], acceptance=["Opt-in approval required", "Private manuscript text is excluded by default", "Lore links back to cases and Cards"]),
    task("wis-113-second-brain-lance", "Index long-form context and lineage through Second Brain/Lance", "Hapa", "Blue", "P1", "backlog", ["wis-021-artifact-store"], acceptance=["Retrieval preserves project/source ownership", "Evidence links return to stable units", "Raw manuscript remains in the owning store"]),
    task("wis-114-quest-keeper-sync", "Expose roadmap, tickets, runs, and release truth in Quest Keeper", "Hapa", "QuestKeeper", "P1", "backlog", ["wis-009-hapa-registration", "wis-071-opportunity-workflow"], acceptance=["Board and app ticket projections are distinguished", "Counts reconcile", "Events remain append-only"]),
    task("wis-115-overcard-composition", "Compose Cards, Sets, Hands, and workspace placements with Hapa Overcard", "Hapa", "Green", "P2", "backlog", ["wis-012-subdeck-taxonomy"], acceptance=["Placement never grants authority", "Source Card IDs/revisions remain intact", "Drag/drop changes are event-backed"]),
    task("wis-116-janus-world", "Project accepted world/story events into Janus World", "Hapa", "Blue", "P2", "backlog", ["wis-041-world-systems", "wis-100-tool-authority"], acceptance=["Proposal-only and live state are distinct", "No live mutation without authorization", "Round-trip lineage is preserved"]),
    task("wis-117-portable-export", "Export portable project, Card, story-state, and case bundles", "Hapa", "Red", "P1", "backlog", ["wis-021-artifact-store", "wis-020-experience-integrity"], acceptance=["Manifest hashes every artifact", "Private/public scopes are explicit", "Restore test reconstructs current projections"]),
    task("wis-118-multiwriter", "Design multi-human/agent branches, merge, signatures, and federation", "Hapa", "Overwatch", "P2", "backlog", ["wis-072-branch-diff", "wis-100-tool-authority"], acceptance=["Single-writer origins remain clear", "Conflicts require explicit resolution", "Per-actor feeds can replay deterministically"]),

    task("wis-120-web-security", "Harden CSRF, sessions, headers, rate limits, and non-loopback policy", "Release", "Red", "P0", "ready", ["wis-005-shared-feature-spine"], acceptance=["Security tests cover bearer and browser paths", "Non-loopback needs explicit secure config", "Secrets never enter URLs or logs"]),
    task("wis-121-private-encryption", "Add at-rest project encryption and scoped key integration", "Release", "Red", "P2", "backlog", ["wis-120-web-security"], acceptance=["Key material stays in Hapa Keys/OS keychain", "Recovery is documented", "Search/index leakage is bounded"]),
    task("wis-122-backup-restore", "Implement backup, restore, repair, and projection rebuild drills", "Release", "Overwatch", "P0", "backlog", ["wis-021-artifact-store", "wis-020-experience-integrity"], acceptance=["Fresh restore reproduces heads and health", "Corruption is reported", "No rejected case or source pointer is lost"]),
    task("wis-123-novel-benchmark", "Benchmark 50k, 150k, and serial-scale projects", "Release", "Red", "P0", "backlog", ["wis-032-incremental-distill"], acceptance=["Import/query/distill/edit budgets are defined", "Memory and DB growth are measured", "Incremental work is proven"]),
    task("wis-124-accessibility-browser-qa", "Run desktop/mobile/keyboard/screen-reader/reduced-motion browser QA", "Release", "Green", "P0", "ready", ["wis-005-shared-feature-spine"], acceptance=["Core workflow is keyboard complete", "Mobile has no hidden required action", "Console and accessibility audit are clean"]),
    task("wis-125-desktop-package", "Package a signed/restart-safe desktop launcher and service lifecycle", "Release", "Red", "P1", "backlog", ["wis-120-web-security", "wis-124-accessibility-browser-qa"], acceptance=["Start/stop/restart and port conflict paths work", "Data location is explicit", "No token appears in renderer state"]),
    task("wis-126-documentation-release", "Publish operator, author, agent, schema, API, recovery, and contributor docs", "Release", "Blue", "P1", "backlog", ["wis-110-anvil-adapter", "wis-117-portable-export"], acceptance=["Docs match live routes/commands", "Truth boundaries and known gaps are prominent", "Examples use safe fixtures"]),
    task("wis-127-real-novel-pilot", "Run an approved real novel pilot with author review", "Release", "Human", "P0", "backlog", ["wis-077-acceptance-gate", "wis-123-novel-benchmark", "wis-126-documentation-release"], acceptance=["Author grants scope and privacy authority", "At least ten comparable Card cycles complete", "Outcome and friction report is human-reviewed"]),
    task("wis-128-ultimate-release-gate", "Pass the Ultimate Writer's Studio release gate", "Release", "Human", "P0", "backlog", ["wis-127-real-novel-pilot", "wis-122-backup-restore", "wis-125-desktop-package", "wis-114-quest-keeper-sync"], acceptance=["UI/API/CLI parity is verified", "Append-only lineage and recovery are proven", "Human accepts creative authority, privacy, quality, and lovability"]),
]


def main():
    config_path = BOARD_ROOT / "config" / "projects" / f"{PROJECT_ID}.json"
    seed_path = BOARD_ROOT / "seed" / f"{PROJECT_ID}.events.ndjson"
    data_path = BOARD_ROOT / "data" / PROJECT_ID / "events.ndjson"
    if config_path.exists() or seed_path.exists() or data_path.exists():
        print(json.dumps({"ok": True, "created": False, "reason": "board already exists", "projectId": PROJECT_ID}))
        return
    config = {
        "id": PROJECT_ID,
        "name": "Hapa Wisdom Studio · Ultimate Writer's Studio",
        "summary": "Build the ultimate Card-guided, Avatar-enabled, novel-scale writing and editing studio with source truth, modular revision, and append-only Experience.",
        "active": True,
        "protocolVersion": "hapa-overwatch-kanban/0.1.0",
        "seedEventsPath": f"seed/{PROJECT_ID}.events.ndjson",
        "columns": [
            {"id": "backlog", "label": "Backlog", "intent": "Dependency-held or later-phase roadmap."},
            {"id": "ready", "label": "Ready", "intent": "Source-grounded and unblocked work."},
            {"id": "in_progress", "label": "In Progress", "intent": "Actively owned work."},
            {"id": "blocked", "label": "Blocked", "intent": "Waiting on evidence, authority, dependency, or external state."},
            {"id": "review", "label": "Review", "intent": "Evidence awaiting explicit human Review Gate."},
            {"id": "done", "label": "Done", "intent": "Verified work with append-only evidence."},
        ],
        "actors": [
            {"id": "QuestKeeper", "label": "QuestKeeper", "role": "Board coverage and metrics.", "color": "#37d7ff"},
            {"id": "Overwatch", "label": "Overwatch", "role": "Dependencies, integration, and release truth.", "color": "#f5c85c"},
            {"id": "Blue", "label": "Blue", "role": "Schemas, source truth, lineage, and architecture.", "color": "#42b7ff"},
            {"id": "Red", "label": "Red", "role": "Agents, runtime, security, scale, and rollback.", "color": "#ff536f"},
            {"id": "Green", "label": "Green", "role": "Writer experience, narrative views, and accessibility.", "color": "#4be38a"},
            {"id": "Human", "label": "Human", "role": "Creative authority, privacy, and Review Gate.", "color": "#d6d8ff"},
        ],
        "protocol": {
            "sourceTruthHierarchy": [
                str(APP_ROOT),
                "/Users/calderwong/Desktop/boba-tea-strum-set",
                "/Users/calderwong/Desktop/Hapa_Worldbuilding_Wiki",
                "/Users/calderwong/Desktop/.Overwatch",
                "/Users/calderwong/Desktop/hapa",
                "Hapa Overwatch Kanban append-only event log and Quest Keeper projections",
                "Second Brain retrieval and profile notes",
            ],
            "recordRule": "Implementation truth stays in the app; source research stays immutable; every task, decision, blocker, verification, and release claim appends to the board event stream.",
            "paritySurfaces": ["UI", "API", "CLI", "DATA", "CARDS", "AGENTS", "DOCS", "TESTS", "ACCESSIBILITY", "SECURITY"],
            "safeActionPolicy": "Keep manuscripts and runtime databases private/local; no external publishing, paid model calls, canon promotion, credential use, or live cross-node mutation without explicit scoped authority.",
            "questKeeper": {"nodeId": "hapa-wisdom-studio", "nodePath": str(APP_ROOT), "source": "live-app-plus-source-audit", "consolidatedBy": "hapa-quest-keeper"},
        },
    }
    base = datetime(2026, 7, 13, 2, 0, tzinfo=timezone.utc)
    events = [{
        "id": "wis-seed-protocol", "project_id": PROJECT_ID, "ts": base.isoformat().replace("+00:00", "Z"),
        "actor": "QuestKeeper", "type": "protocol_note", "task_id": None, "parent_event_id": None,
        "visibility": "project", "protocol": {"truthStatus": "verified_event", "recordOwner": "hapa-overwatch-kanban", "source": "user-request-2026-07-12"},
        "links": [{"label": "Hapa Wisdom Studio", "href": str(APP_ROOT)}, {"label": "Source review", "href": str(APP_ROOT / "docs" / "SOURCE_REVIEW.md")}],
        "payload": {"title": "Ultimate Writer's Studio board initialized", "body": "Use all reviewed research and the 160 Wisdom Cards to build a novel-scale, Card-guided, Avatar-enabled studio with UI/API/CLI parity and append-only Experience."},
    }]
    for index, item in enumerate(TASKS, start=1):
        event_time = base + timedelta(milliseconds=index)
        events.append({
            "id": f"wis-seed-{index:03d}", "project_id": PROJECT_ID,
            "ts": event_time.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "actor": item["owner"], "type": "task_created", "task_id": item["taskId"],
            "parent_event_id": None, "visibility": "project",
            "protocol": {"truthStatus": "verified_event", "recordOwner": "hapa-overwatch-kanban", "source": "source-review-and-product-design"},
            "links": [{"label": "Product design", "href": str(APP_ROOT / "docs" / "PRODUCT_DESIGN.md")}],
            "payload": item,
        })
    events.append({
        "id": "wis-seed-checkpoint", "project_id": PROJECT_ID,
        "ts": (base + timedelta(seconds=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "actor": "Overwatch", "type": "checkpoint", "task_id": None, "parent_event_id": None,
        "visibility": "project", "protocol": {"truthStatus": "verified_event", "recordOwner": "hapa-overwatch-kanban", "source": "mvp-verification"},
        "links": [{"label": "README", "href": str(APP_ROOT / "README.md")}],
        "payload": {"title": "Working MVP and ultimate roadmap baseline", "body": f"{sum(t['column']=='done' for t in TASKS)} verified MVP tasks are Done; {sum(t['column']=='ready' for t in TASKS)} unblocked tasks are Ready; the remaining dependency-ordered roadmap is Backlog.", "taskCount": len(TASKS)},
    })
    text = "\n".join(json.dumps(event, separators=(",", ":")) for event in events) + "\n"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    seed_path.parent.mkdir(parents=True, exist_ok=True)
    data_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    seed_path.write_text(text, encoding="utf-8")
    data_path.write_text(text, encoding="utf-8")
    print(json.dumps({"ok": True, "created": True, "projectId": PROJECT_ID, "taskCount": len(TASKS), "config": str(config_path), "events": str(data_path)}))


if __name__ == "__main__":
    main()
