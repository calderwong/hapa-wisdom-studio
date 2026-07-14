# Ultimate Hapa Writer's Studio Product Design

## North star

A writer should be able to add a novel and immediately receive a durable,
inspectable model of what the material appears to answer: who exists, what each
person wants and believes, what changes in every scene, which events cause
others, what promises and questions are open, how chronology and knowledge
move, which world systems constrain action, and where the Wisdom Cards find
evidence or uncertainty.

The Studio should then let a human or Hapa Avatar improve that work in modular,
reversible increments—through the UI, API, or CLI—without losing voice, canon,
intent, dissent, rejected experiments, or the origin of any recommendation.

## The writing object is larger than prose

```text
Project Constitution
└── Manuscript / accepted head
    ├── Parts → Chapters → Scenes → Beats → Source spans
    ├── Characters ↔ Relationships ↔ Knowledge / belief states
    ├── Plot points ↔ Causal edges ↔ Arcs ↔ Promises / threads
    ├── Timeline ↔ Story time / discourse time / world history
    ├── Places ↔ Factions ↔ Institutions ↔ World systems
    ├── Genre / audience / reader-experience contracts
    └── Diagnostics ↔ Wisdom answers ↔ opportunity tickets
```

Every box is an enduring identity with append-only revisions. A current
Character sheet or Timeline is a projection, not a history rewrite.

## Core experience

### 1. Import and distill

- Ingest Markdown/plain text now; add DOCX, EPUB, Fountain, Final Draft, Google
  Docs, and Scrivener adapters through the same source-document contract.
- Preserve the source digest and create stable hierarchical units.
- Run clearly labeled deterministic extraction first, then optional
  provider-backed semantic distillation. Provider participation is not Avatar
  participation.
- Plan semantic passes at book, part, chapter, scene, beat, or span scale.
  Oversized units resolve to bounded Beats (or Spans when no Beats exist), and
  each selected unit is one verified-provider invocation with no heuristic
  fallback.
- Seal entity, relationship, causality, chronology, reader-effect, and
  world-system candidates to exact, uniquely occurring source quotations and
  concrete provider/model/adapter/prompt versions.
- Review candidates as confirmed-candidate-not-canon, rejected, deferred, or
  needs-revision through append-only decisions. Replay and recovery must prove
  the stored source and lineage without changing canon.
- Create enduring answers for all 160 Cards with explicit evidence states:
  supported candidate, insufficient evidence, conflicting evidence, or not
  applicable. Semantic-distillation candidates do not silently become Card
  answers.
- Never promote a named entity or inferred plot function to canon without
  review.

### 2. See the same novel many ways

- Plain manuscript and side-by-side versions.
- Durable reverse-outline Storyboards, Scene Cards, and Beats with append-only
  revisions, decision states, source links, alternatives, and recovery.
- Character engines, arcs, relationships, status, and knowledge matrix.
- Plot/causality graph and promise/M.I.C.E. thread ledger.
- Chronological and discourse timelines.
- POV/focalization and reader-uncertainty maps.
- World graph, map, causal-loop, stock-flow, cultural/ethical source matrix,
  and shock simulation.
- Genre contract, pacing/attention, cognitive-load, emotion, and diagnostic
  heatmaps.
- Wisdom answer coverage, dissent, confidence, and experience health.

All views operate on the same IDs and revisions. Selecting an event highlights
its manuscript evidence, characters, world systems, causal parents/children,
and active Card findings.

### 3. Convene an Avatar Council

The default logical roles are:

- Human / declared Avatar: Creative Director and final authority.
- Red Reaper: Router / Card Scout.
- Independent Card Advocates: one sealed run per Card.
- Blue Architect: Revision Architect and cross-card synthesis.
- Leo Bard: Writer / Implementer on a branch.
- Structure-Dog: Continuity Librarian and Sentinel.
- Audience-matched blind readers: randomized before/after evaluation.

Specialist seats may be added for Narrative Architecture, Character
Psychology, Reader Simulation, Genre, World Systems, Cultural/Ethical Review,
Focalization, Timeline, Voice, and Proof. Actor identity and logical role are
separate so one model cannot quietly diagnose, implement, and certify itself.

Stable identity discovery for these seats is implemented through the optional
loopback Hapa Agent Registry client. A seat may name an explicit
`registryAgentId`, its separate logical `role`, and required public
capabilities. An exact active match records public capabilities, Avatar status,
Registry version/check-time/digest evidence, and discovery-only authority. It
is labeled `eligible-not-invoked`: identity resolution does not mean that the
Avatar executed, reasoned, approved, or changed the manuscript. Concrete
participation still requires a separately recorded executor binding and
invocation.

Unbound role templates and disabled, offline, incompatible, inactive, or
capability-mismatched Registry records remain visibly unresolved. The Studio
does not convert a logical seat into a fake actor, grant mutation authority from
a capability advertisement, or hide an offline dependency behind an implicit
fallback.

### 4. Make one attributable change

Each cycle selects no more than three Cards and creates one Revision
Transaction containing exact target, evidence cluster, hypothesis, bounded
action, allowed operations, invariants, predicted deltas, Sentinel thresholds,
validation, rollback, owner, and decision state.

The writer can preview, annotate, branch, accept, partially accept, reject,
defer, or roll back. Large edits may replace a Scene/Chapter/Arc, but still
arrive as modular proposals with affected-object previews.

Partial acceptance is an explicit human decision plane, not a text-splice
shortcut. It binds one exact current accepted head, BranchDiff, and Patch
Preview; requires an `accept` or `discard` decision for every exact operation;
and retains every discarded span in immutable lineage with one bounded internal
follow-up record. The accepted subset is shown as a deterministic projection
only. A new derived BranchDiff plus a separate human accepted-head decision are
still required before manuscript prose changes, and direct acceptance of the
original whole diff is blocked so rejected spans cannot return accidentally.
See `PARTIAL_MERGE.md`.

### 5. Assess and learn

Blind evaluators score the Primary, Companion, Sentinel, reader effect,
continuity, and holistic intent. Acceptance requires the Primary to improve,
audience-matched preference or effect confirmation, no unapproved Sentinel
regression, no canon violation, and adequate confidence.

Every result appends Experience to the Cards. Rejected experiments remain
searchable. Over time the Studio learns routing yield, author preferences,
agent calibration, common regressions, and context-specific Card value without
silently changing the Card's definition.

## UI spaces

The working Studio organizes the experience into nine spaces:

1. **Studio:** projects, Constitution, import, heuristic baseline, and coverage.
2. **Manuscript:** plain text, hierarchy, versions, annotations, and structural
   inspection.
3. **Story World:** Scene, Character, Plot, Timeline, Relationship, Promise,
   World, Faction, Genre, and Reader projections.
4. **Storyboard:** create and organize durable Storyboards, Scene Cards, and
   Beats; append content/decision revisions; inspect exact lineage; verify and
   recover rebuildable heads without changing prose.
5. **Wisdom Library:** browse, search, compare, inspect definition/history,
   validate, see Experience, and forge a new revision.
6. **Semantic Distillation:** select a bounded hierarchy unit, run the separately
   canary-verified provider, inspect exact scope/evidence/counterevidence,
   append human review decisions, replay a batch, and verify stored lineage.
7. **Card Reasoning Lab:** context assembly, deterministic human Card validation
   or verified-provider routing/reasoning, sealed advocates, and visible Agent
   Registry eligibility that remains distinct from actual participation.
8. **Changes:** dependency-aware opportunity tickets and one-transaction WIP.
9. **Experience:** end-to-end lineage from source span and Card revision to
   recommendation, decision, resulting revision, outcome, and lesson.

The durable Storyboard surface does not imply that the unavailable AI
`storyboard` run mode generated an artifact. Likewise, semantic distillation is
a candidate-review workflow, not prose generation, rewriting, canon promotion,
or Avatar execution.

## Scale and performance design

- Stable unit IDs and content digests prevent evidence anchors from silently
  drifting between versions.
- Novel text is chunked by semantic headings/scene boundaries; Cards operate on
  bounded units plus explicit boundary-context manifests.
- Provider-backed semantic distillation is capped at 24,000 source characters
  per hierarchy unit. Planning decomposes oversized units deterministically,
  but never invents semantic findings or substitutes a fake model result.
- Full before/after text does not belong in Card Experience events. Events carry
  content-addressed references, source-span IDs, quote digests, and outcome
  metadata.
- Current objects, coverage, health metrics, graphs, and timelines are
  rebuildable projections over append-only source and decision history.
- Incremental recomputation keys off content digest and affected dependency
  neighborhoods, not whole-library reruns.

## Lovability principles

- The screen should help the writer remain inside the work, not stare at an AI
  chat transcript.
- Cards appear as living lenses with evidence and history, not commandments.
- The app must name what a change preserves, not only what it repairs.
- Dissent stays visible until a human resolves the tradeoff.
- “No Card” and “not enough evidence” are valid outcomes.
- Scores remain diagnostic, genre-aware, confidence-labeled, and overridable.
- The system protects strangeness, ambiguity, voice, and ethical commitments
  from generic smoothing.
