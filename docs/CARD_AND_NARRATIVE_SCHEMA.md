# Card and Narrative Schema

## Wisdom Card definition versus Experience

A Wisdom Card definition is a versioned quality hypothesis. Experience is the
append-only record of using a specific Card revision in a specific context.
Experience never becomes an unbounded text blob inside the definition.

`hapa.wisdom-card.v1` contains:

- identity: stable Card ID, name, kind, deck, subdeck;
- claim: the atomic quality hypothesis;
- activation: human trigger prose, tags, unit/stage gates, and typed Card edges;
- evaluation: protocol, evidence to extract, 0/2/4 anchors, peer comparison,
  and output artifacts;
- advice: one bounded pattern and success-test template;
- guardrails;
- provenance: lineage, sources/locators, source digest, citation status;
- revision: immutable revision ID/number, parent, reason, actor, time;
- experience projection: rebuildable counts/health only.

See `schemas/wisdom-card.schema.json`.

### Source Registry and Card source provenance

`hapa.source-registry.v1` freezes the six `S1`–`S6` report classes at Registry
version `1.0.0`. Each `hapa.source-registry-entry.v1` contains a stable source
ID, source-heading title, opaque `hapa-source://` URI, pinned byte/content
digests, safe custody basename and verified aliases, whole-document locator,
exact Markdown-section locators, report-local opaque citation markers, metadata
truth labels, and an entry digest. Author, authored date, and report version are
not inferred when the source does not state them.

`hapa.opaque-source-citation.v1` locators use opaque IDs and
`hapa-cite://` URIs. Exact source spans carry bounded line ranges and span
digests. Report-local markers additionally carry exact line/column ranges,
marker text/digest, and opaque token lists, but their external targets remain
`unresolved-not-recoverable-from-pinned-corpus`. Absolute custody paths and
`file://` URIs are forbidden in public or model-facing projections.

Each current Wisdom Card embeds `hapa.card-source-provenance.v1`. Its
`sourceReportRefs` resolve catalog `Source Reports` tokens to exact Registry
entries. Its `sourceSectionRefs` preserve exact catalog-row `Source Sections`
labels and catalog row/field digests without claiming that a label maps to one
specific report heading. The provenance digest binds the Registry, catalog,
row, tokens, and labels.

`hapa.source-registry-replay.v1` is read-only. It rebuilds from pinned custody
and checks the supplied, computed, rebuilt, and frozen Registry digests, every
entry digest, and exact document equality. A correction appends a Registry
version and retains v1 identifiers; it never edits v1 in place.

Card import verifies this complete contract before opening its transaction.
An identical live re-import leaves current Card revision IDs untouched. A
deliberately versioned catalog, relationship, or Registry provenance change
changes the Card source digest and appends a new Card revision; existing runs
remain bound to their historical revision, while new canaries, all-Card answer
coverage, and Card protocol runs must use the new current revision. Frozen-v1
custody or projection drift blocks the import.

See `schemas/source-registry.schema.json`,
`schemas/opaque-source-citation.schema.json`,
`schemas/card-source-provenance.schema.json`, and
`schemas/source-registry-replay.schema.json`.

### Wisdom Tag Registry and Card tag projection

`hapa.wisdom-tag-registry.v1` is the replayable public projection of exact
`Group Tags`, `Deck`, and `Subdeck` catalog fields. It contains stable canonical
tag, Deck-category, Subdeck-family, alias, and opaque locator IDs; source counts;
normalization and collision audits; truth labels; and a Registry digest. Public
locators recover exact source labels, order, Card ID, and safe row/field
coordinates without exposing an absolute catalog path or `file://` URI.

The catalog contains 906 tag mentions, 387 exact source labels, and 247 source
singleton labels. V1 has exactly four reviewed singular/plural redirects and
therefore 383 canonical tags, of which 242 occur on one Card. The 12 curated
long-form acronym aliases support exact query resolution but are explicitly
`curator-supplied-query-alias-not-catalog-source-text`. Normalization does not
silently stem, fuzzy-match, or invent synonyms; unknown and ambiguous inputs
remain explicit.

The five `hapa.wisdom-tag-category.v1` records are exact Deck projections. The
140 `hapa.wisdom-tag-family.v1` records are exact Subdeck projections and do not
claim that the catalog already defines a consolidated learning taxonomy. Each
canonical tag carries its original-label evidence, Card membership, category
and family membership, source locators, singleton truth, and digest.

Every current Wisdom Card embeds `hapa.card-tag-projection.v1`. It preserves
the Card's original tag strings and source order while mapping each mention to
one canonical tag ID, exact locator, category IDs, and family IDs. Its digest
and the Tag Registry digest are bound into Card source provenance. This lets
UI, API, CLI, and agents filter canonically without overwriting source text.

`hapa.tag-resolution.v1` reports exact canonical, source-label, alias-redirect,
ambiguous, or unknown outcomes. `hapa.wisdom-tag-registry-replay.v1` rebuilds
from the pinned catalog and checks the supplied, computed, rebuilt, and pinned
Registry digests plus every tag/alias digest and exact document equality. All
lookup, resolve, search, per-Card projection, and replay operations are
read-only and path-safe.

An identical import after the tag projection is current leaves Card revision
IDs unchanged. The first import into a database whose Cards predate the tag
projection, or a deliberately versioned catalog/Registry correction, appends
new Card revisions and moves only current pointers. Historical revisions and
runs remain immutable; subsequent canaries and current-Card work bind the new
revisions.

See `schemas/tag-registry.schema.json`,
`schemas/tag-registry-replay.schema.json`,
`schemas/tag-resolution.schema.json`, and
`schemas/card-tag-projection.schema.json`.

### Typed Card edges

The source catalog's `Dependencies` field is ambiguous and cyclic. The standard
uses typed edges:

- `requires`: strict prerequisite; hard-gated; must form a DAG.
- `recommended_precheck`: inspect first when useful, but does not block.
- `informs`: supplies context.
- `protects`: likely Sentinel relation.
- `related`: retrieval/learning adjacency.
- `reciprocal_system`: intentionally coupled peer, never a prerequisite.

`hapa.card-relationship-registry.v1` freezes all 278 source edges and records a
separate `curator-classified` interpretation: 58 requires, 10 recommended
prechecks, 72 informs, 20 protects, 6 related, and 112 reciprocal-system edges.
Each edge binds source and current target Card revisions, the pinned source
catalog and edge-set hashes, classification manifest/version, edge-specific
rationale, curator identity/authority, review time, cycle disposition, and
Sentinel identity where applicable. `hardGate` is true if and only if the type
is `requires`; that subset is a depth-three DAG. Corrections append a new Card
revision and event. Database triggers forbid editing/deleting Card revisions.

The separate `hapa.activation-bundle-registry.v1` is source-audited rather than
speculative. It records 26 claimed, zero verified, and three label-only bundles
with empty machine-readable members and unresolved role eligibility. The
framework example remains an unattributed example; it never becomes membership.
Retrieval fails closed until source-backed or explicitly curator-approved
membership revisions exist.

See `schemas/card-relationship-registry.schema.json` and
`schemas/activation-bundle-registry.schema.json`. The executable
`hapa.card-dependency-gate.v1` contract expands requested Cards to a
prerequisite-first closure, distinguishes runnable/waiting/satisfied Cards, and
proves the plan is not deadlocked; see `schemas/card-dependency-gate.schema.json`.

## Context Packet

`hapa.writing-context-packet.v1` captures project/manuscript/unit identity,
stage, exact writing, boundary context, intent, genre contract, protected
invariants, change budget, known state, symptoms, baselines, history, forbidden
operations, and explicit truth-label buckets.

At novel scale, `writing` should become a content-addressed reference plus a
bounded excerpt and context manifest. See `schemas/context-packet.schema.json`.

## Semantic Card route

Card routing is a proposal-only decision artifact, not a keyword search and not
a prose mutation. The standard separates three contracts:

- `hapa.semantic-card-router-request.v1`
  (`schemas/semantic-card-router-request.schema.json`) is the verified-provider
  request. It binds a bounded Context + Writing source snapshot and digest to
  exactly 160 compact Card revisions, including each Card's claim, activation,
  tags, declared unit types/stages, evidence protocol, and typed relationships.
- `hapa.semantic-card-router-result.v1`
  (`schemas/semantic-card-router-result.schema.json`) is the trusted expanded
  provider result. It contains zero to three selected Cards, 157 to 160 rejected
  Cards, exact source anchors for every selection, full-catalog decision count,
  source validation, and a result digest.
- `hapa.semantic-card-route.v1`
  (`schemas/semantic-card-route.schema.json`) is the sealed route returned to UI,
  API, CLI, and downstream run orchestration. It includes the source/catalog
  snapshots, execution identity, all selected and rejected decisions, gate
  results, `No Card` reason, provider verification, authority boundary, and a
  canonical record digest.

The deterministic path never auto-routes from keywords. With one to three
explicit human Card IDs it validates only those candidates; without them it
returns `No Card` and `verified-provider-required`. Human selection is not
semantic evidence, so its evidence gate is deferred until the Card protocol
tests applicability.

The verified-provider path sees all 160 Cards and may nominate zero to three.
Each nomination requires one verbatim source quote. The trusted
adapter accepts a quote only when it occurs exactly once in the routed source,
then derives its offsets, quote digest, source digest, and source-text truth
label. The adapter records every non-nominated Card as a bounded
`not-nominated-by-provider` decision, so `selected + rejected` is always 160.

Every nominated Card passes:

- exact-evidence and source-snapshot checks;
- hard scope and development-stage matches when the Card declares them; empty
  declarations remain nonblocking `undetermined` source gaps and are never
  inferred from tags;
- the curator-classified hard `requires` DAG, using explicit satisfied Card IDs;
- Sentinel eligibility through a typed `protects` edge or declared protection
  tag/invariant match, plus a required surviving Primary;
- verified activation-bundle membership when an operational bundle is
  requested; label-only or unresolved bundles force `No Card` without fallback;
- proposal-only authority, which cannot change accepted prose, canon, Cards, or
  project state.

A failed hard gate demotes the nomination to `rejected`. Zero surviving Cards is
a first-class `No Card` outcome with a reason and suggested next actions. The
execution participant is recorded as `human-selection`, `deterministic-policy`,
or `provider-model`; a provider-model is not an Avatar, and every route records
`avatarParticipation: "not-invoked"`.

`POST /v1/card-routes/preview`, CLI `route-preview`, and the Card Lab preview
return the same sealed route without persisting it. Preview always performs zero
writes. A `No Card` run likewise creates no run, Experience, Revision
Transaction, Proposal, accepted-head update, or external mutation.

## Card Run Record

Every sealed advocate run stores:

- Card and revision IDs, role, Advocate identity;
- applicability, unit, peer set;
- exact evidence and counterevidence;
- quality, impact, confidence, dependency multiplier, priority, percentile;
- diagnosis and alternative explanation;
- exactly one bounded action;
- preserve note, success test, predicted gain, regression risks;
- lineage, guardrail, truth boundary, and seal time.

The record is immutable. Corrections append another Experience event or a new
run.

Provider-backed runs use `hapa.card-protocol-run.v1` in
`schemas/card-protocol-run.schema.json`. The seal includes the complete Card
revision protocol snapshot, applicability rationale, exact evidence and
counterevidence, the selected literal 0/2/4 rubric anchor and comparison,
diagnosis and alternatives, exactly one unit-bounded action, preserve note,
success test, every guardrail check, current provider/model/prompt/tool and
verification provenance, accepted-head/source validation, timestamp, and a
canonical record digest. Database triggers reject update or deletion of the
sealed `card_run_records` row. Corrections require a new run and new Experience.
The model supplies semantic judgments and verbatim unique source quotes. The
trusted adapter—not the model—derives quote offsets/digests, score anchor text,
guardrail text, bounded target fields, and protected invariants before the final
contract and seal validation.
The executor also requires the invocation's provider/model/adapter artifacts to
match the still-current canary exactly after inference. The standalone seal
validator replays the nested provider contract, Card/unit/source relationships,
participant truth constants, source counts and digests, provider response
digest, and record digest; recomputing only an outer digest cannot legitimize a
mutated record.

Semantic distillation uses a separate capability gate. A Card/routing canary is
not sufficient: `hapa.semantic-distillation-canary.v1` binds the exact request,
prompt, provider response, trusted sealed batch, and aggregate verification
digests for a supported causal fixture. A real distillation invocation must
match that still-current provider, adapter, model, prompt, and concrete version
set both before and after inference.

## Revision Transaction

The transaction turns several Card outputs into one experiment. It contains
the exact target and base, selected Cards/roles, evidence cluster, root-cause
hypothesis, one bounded action, allowed operations, protected invariants,
predicted deltas, Sentinel thresholds, validation, rollback, owner, and status.

See `schemas/revision-transaction.schema.json`.

## Revision-pass policy, transition, and decision ledger

The revision-pass subsystem is a deterministic proposal gate around a Revision
Transaction. It does not perform the transaction. One project branch owns one
stable track; the track points only through append-only records and is bound to
the accepted manuscript version and digest captured by its current policy.

`hapa.revision-pass-policy.v1`
(`schemas/revision-pass-policy.schema.json`) freezes:

- policy, project, base-version, and base-digest identity;
- the exact six-pass order `macro-architecture` → `story-sequence` →
  `scene-design` → `beat-dynamics` → `prose-shaping` → `line-proof`;
- each pass's ordinal, scale, purpose, target types, and proposal operations;
- finer-work deferral, coarser-work fail-closed, and never-silently-discard
  policy;
- the bounded-human-experiment rule and non-overrideable dangerous-operation
  rule;
- proposal-only/no-mutation/no-provider/no-Avatar authority; and
- a replayable policy digest.

`hapa.revision-pass-transition.v1`
(`schemas/revision-pass-transition.schema.json`) is one element of a linear pass
movement chain. It records track/project/branch, sequence, parent transition and
digest, from/to passes, exact policy snapshot and digest, base version/digest,
reason, actor/time, authority, and record digest. Normal transitions are only
between adjacent passes. Rebase is represented by another transition at the
same pass that references a newly appended policy snapshot bound to the new
accepted head; it never rewrites a prior policy or transition.

`hapa.revision-pass-gate-request.v1`
(`schemas/revision-pass-gate-request.schema.json`) binds one proposed Revision
Transaction evaluation to:

- evaluation/transaction/project/base/policy identity and the current pass;
- one bounded action, explicit allowed operations, protected invariants,
  rollback reference, owner, proposal status, and evaluation time;
- the expected previous decision digest; and
- one to one hundred suggestions, each with a stable action ID, exact
  `{targetType,targetId,targetDigest}`, operation, summary, and nullable bounded
  human experiment.

An experiment uses `hapa.revision-pass-exception.v1` inside the request. It must
name the exact suggestion target and operation, a hypothesis, stop rule,
authorization and expiration times, and an explicit `actorType: human` actor.
Provider, agent, Avatar, role-template, and system identities cannot authorize
it. An experiment remains proposal-only and cannot expand the transaction's
operations or override `accept`, `partially-accept`, `apply`,
`merge-to-accepted-head`, `overwrite`, `delete-history`, `promote-canon`,
`external-mutation`, or `invoke-avatar` prohibitions.

Every suggestion produces one `hapa.revision-pass-decision.v1`
(`schemas/revision-pass-decision.schema.json`) with one of:

| Status | Stored meaning |
| --- | --- |
| `eligible-proposal` | Native to the current pass and allowed by the proposal transaction. |
| `deferred` | Belongs to a later, finer pass; the exact suggestion is preserved and `scheduledPassId` names the destination. |
| `blocked` | Belongs to a closed coarser pass, exceeds current/transaction authority, or uses a never-authorized operation. |
| `exception-proposal` | An explicit human bounded experiment was valid at evaluation time. |

The decision preserves the entire original suggestion plus target, operation,
summary, reason codes, optional exception identity, current-pass identity,
previous-decision digest, timestamp, truth/authority constants, and record
digest. Decision identity is deterministic from the evaluation, action, and
previous chain tail. `hapa.revision-pass-gate-result.v1`
(`schemas/revision-pass-gate-result.schema.json`) contains the ordered decisions,
per-status counts, prior and terminal decision digests, and a result digest.

The store persists immutable track, policy snapshot, transition, evaluation,
and decision rows. Each evaluation and all its decisions append in one database
transaction after optimistic checks on the expected transition ID, expected
decision tail, current accepted-head version/digest, branch, policy, and target
digests. An evaluation ID may be replayed idempotently only with its identical
request; conflicting reuse or any stale input writes nothing. Database triggers
forbid update and deletion.

Replay reconstructs one stored result from its policy snapshot, request,
accepted-head binding, and preceding decisions and requires the identical result
digest. Recovery walks every policy, transition, evaluation, and decision link
read-only. Neither path repairs content or changes a projection.
Across every record, eligible means only eligible to remain a proposal: there is
no manuscript, accepted-head, canon, external-state, provider, or Avatar
mutation and no implied acceptance.

## Card Experience event

`hapa.card-experience-event.v2` is an immutable record in one hash-linked
project/Card chain. It binds the exact Card revision; previous event ID/digest;
record and event digests; explicit `correctsEventId` or `supersedesEventId`;
actor, source, run, proposal, and decision provenance; digest-only evidence;
bounded outcome measures; and occurred/recorded timestamps. Raw manuscript,
quotes, replacements, and before/after prose are forbidden.

Corrections append `experience-corrected`; supersessions append
`experience-superseded`. The corrected record remains historical and cannot be
updated or deleted. Targets must be current and belong to the same project,
Card, and record lineage. Legacy rows remain byte-preserved behind a sealed
`legacy-unsealed-v0` boundary and are projected publicly through payload
digests rather than their old raw JSON.

`hapa.card-experience-projection.v1` and `hapa.card-health.v1` rebuild
deterministically from sequence zero or a persisted
`hapa.card-experience-cursor.v1` checkpoint. Replay is read-only. Recovery
repairs only those derived projections and never changes ledger rows. See the
seven `schemas/card-experience-*.schema.json` contracts.

Useful event types include routed, gated-out, run-sealed,
diagnosis-confirmed/refuted, intervention-proposed/implemented,
evaluation-recorded, accepted/rejected/partial/rolled-back,
guardrail-triggered, human-override, experience-note, and
card-change-proposed/approved/retired.

`routed` and `gated-out` are durable only when a later authorized workflow
explicitly appends them. Route preview and every `No Card` result append no
Experience events.

## Manuscript hierarchy and boundary corrections

`hapa.manuscript-hierarchy.v1` is the source-bound structural projection for a
manuscript version. It contains exactly one Book root and nested Part, Chapter,
Scene, Beat, and sentence Span units. Every unit records a stable ID, parent,
ordinal/path, exact global offsets, source digest, word count, overlapping
legacy chunk IDs, and the boundary signal that produced it. Stable identity is
derived from project, ancestry, unit type, content, and duplicate occurrence;
manuscript-version and chunk references remain version-specific provenance.

The base manifest is immutable. Human boundary changes append
`hapa.hierarchy-correction.v1` Split or Merge events in one linear chain. Each
correction records superseded and replacement units, child reparenting,
reason/actor, and verified before/after projection digests. Inspection replays
the base and every correction, rejecting stale edits, non-adjacent merges,
crossing child boundaries, broken parents, invalid offsets, or digest drift.
Database triggers prohibit update or deletion of either manifests or
corrections. See `schemas/manuscript-hierarchy.schema.json` and
`schemas/hierarchy-correction.schema.json`.

## Story Object

A Story Object owns a stable project-scoped identity and an append-only revision
chain. Current types include Scene, Character, Plot Point, and Timeline Event.
The complete standard adds Beat, Arc, Promise, M.I.C.E. Thread, Relationship,
Knowledge/Belief State, Location, Faction, Institution, World System, World
Claim, Genre Contract, Voice/Style, Reader Effect, Continuity Ticket, and
Research/Ethics Source.

Every revision stores:

- payload;
- source/evidence references;
- truth status (`source-derived`, `human-asserted`, `canon`,
  `heuristic-inference`, `agent-hypothesis`, `conflicting`, `deprecated`);
- confidence;
- derivation method and actor;
- parent and revision number.

Relationships are their own append-only edge records. Removing a relationship
appends a superseding/tombstone event; it does not erase the prior edge.

## Durable Storyboard artifacts

The storyboard store is a durable planning layer distinct from both Story
Objects and accepted manuscript prose. It owns three project-scoped artifact
types: `storyboard`, `scene-card`, and `beat`. Identity is deterministic from
project, type, and a normalized stable key, so reordering a board never changes
an artifact ID. Optional alternative-group identity is likewise deterministic
from the project and a caller-supplied group key.

Every artifact has one strictly linear append-only revision chain. A revision
records:

- one of `draft`, `proposed`, `accepted`, `rejected`, `deferred`, or
  `superseded` as an explicit planning decision state;
- a type-specific payload (scene goal, pressure, conflict, decision, state
  change, residue, reader yield, causal links, and involved Character IDs;
  Beat goal, pressure, conflict, purpose, character intent, action, obstacle,
  turn, decision, state change, residue, reader yield, causal links, and
  involved Character IDs; or the Storyboard's dramatic and sequencing spine);
- exact source hierarchy unit IDs pinned to a manuscript version, manifest,
  and projection digest;
- Story Object, Card revision, analysis run, parent, causal, and alternative
  artifact links that are checked against the same project;
- origin, actor, method, and any verified provider/model/invocation provenance;
- revision number, exact parent, actor/time, and a canonical record digest.

SQLite triggers prohibit revision update or deletion and prohibit Storyboard
identity drift. A stale revision parent fails atomically. Creating or revising
a planning artifact never moves the accepted manuscript head.

Verified Card-guided generation is an implemented producer for this same store:

- `hapa.card-guided-storyboard-request.v1`
  (`schemas/card-guided-storyboard-request.schema.json`) binds one accepted
  manuscript/hierarchy snapshot, one to sixteen explicit source units,
  non-rejected semantic-candidate revisions, one to three sealed Card protocol
  runs, current Characters, concrete provider/model/prompt verification, and
  proposal-only authority.
- `hapa.card-guided-storyboard-provider-result.v1`
  (`schemas/card-guided-storyboard-provider-result.schema.json`) returns one to
  three separate proposals. Every Storyboard, Scene, and Beat value is either a
  `grounded-proposal` with text or `unknown` with null text and a required
  evidence gap. Scenes and Beats carry source units, Character IDs, causal
  links, and exact source/semantic-candidate/Card-protocol provenance.

Trusted validation seals unique source quotes, rejects unknown IDs and stale
inputs, requires all selected semantic and Card provenance, checks Character
references, keeps alternatives separate, and requires an acyclic connected Beat
graph with meaningful core values. Provider proposals that merely repeat the
first source sentence as a shallow board fail validation. Each accepted proposal
is appended as a distinct `proposed` Storyboard with child Scene Cards and Beats;
their provenance notes preserve the request/result/verification digests and
structured unknown evidence. The stored display payload renders every unknown
explicitly rather than inventing content.

Generated artifacts record provider-model participation and
`avatarParticipation: not-invoked`. They do not move the accepted manuscript
head, promote canon, rewrite prose, mutate external state, or accept themselves.
Alternatives share deterministic group lineage but remain separate artifacts.

Recovery replays every chain and recomputes every record seal. It reports a
project projection digest and can repair only a wrong
`story_artifacts.current_revision_id` pointer when the underlying immutable
chain verifies. It never repairs or hides a broken chain and never changes
manuscript state. See `schemas/story-artifact.schema.json`,
`schemas/story-artifact-create.schema.json`,
`schemas/story-artifact-revision-request.schema.json`, and
`schemas/story-artifact-recovery.schema.json`.

## Reverse-outline cards and reorder plans

`hapa.reverse-outline-projection.v1` is a rebuildable read model, not a new
source-of-truth Card catalog. One card is derived for every active hierarchy
Scene and Beat. Its stable identity is `reverse-outline:{unitId}` and it carries:

- `cardType`: `scene-card` or `beat`;
- `granularity`: `scene` or `beat`;
- `fields`: required non-empty `goal`, `conflictPressure`, `decisionChange`,
  `residue`, and `readerYield` strings, using explicit Unknown text when no
  exact current artifact establishes a value;
- `sourceBinding`: exact accepted manuscript version/digest, hierarchy
  manifest/projection/revision/correction, stable unit/type/parent/ordinal,
  Unicode start/end offsets, content digest, and source chunk IDs;
- selected and alternative Storyboard artifact lineage, if exact; and
- a canonical `cardDigest`.

`planningOnlyCards` use the same five-field visual vocabulary but cannot be
reordered because their Storyboard artifact does not bind exactly one active
source unit on the accepted hierarchy projection.

`hapa.reverse-outline-plan-request.v1` is closed to a caller-supplied plan ID,
rationale, three expected source bindings, and one to 32 groups. Each group
names one parent/type scope and supplies `originalUnitIds` and
`proposedUnitIds`. Membership must be identical and original order must exactly
equal the current hierarchy group.

The sealed `hapa.reverse-outline-plan.v1` preserves both orders, complete source
bindings, derived moves, an inert branch key, proposal-only authority, and a
record digest. `hapa.reverse-outline-plan-event.v1` forms a linear hash chain:
the first event is `proposed`; exactly one optimistic `undo` or `cancel` action
may append a terminal `undone` or `cancelled` event. The plan and events are
immutable and never contain an apply instruction. Replay returns
`hapa.reverse-outline-plan-replay.v1` with seal/chain validity and whether the
pinned source remains current.

See `schemas/reverse-outline-projection.schema.json`,
`schemas/reverse-outline-plan-request.schema.json`,
`schemas/reverse-outline-plan-event-request.schema.json`,
`schemas/reverse-outline-plan.schema.json`, and
`schemas/reverse-outline-plan-replay.schema.json`.

## Provider-backed semantic-distillation batch

Semantic distillation is the implemented candidate-only extraction plane for
bounded manuscript hierarchy units. It is deliberately distinct from heuristic
`distill`, the Card router, a Card protocol run, the general semantic assertion
ledger, and canon.

The three closed machine contracts are:

- `hapa.semantic-distillation-request.v1`
  (`schemas/semantic-distillation-request.schema.json`) binds one immutable
  project/manuscript/hierarchy/unit snapshot, at most 24,000 source characters,
  concrete provider/adapter/model versions, the versioned prompt digest, the
  six allowed semantic kinds, three evidence statuses, candidate-only
  authority, and a request digest.
- `hapa.semantic-distillation-provider-result.v1`
  (`schemas/semantic-distillation-provider-result.schema.json`) is the raw
  model-facing result. It may contain at most 64 candidates and may supply only
  semantic statements, references, confidence, alternatives, evidence status,
  evidence gaps, and verbatim scope/evidence/counterevidence quotes. It cannot
  provide trusted IDs, offsets, hashes, source bindings, canon status, or
  mutation authority.
- `hapa.semantic-distillation-candidate-batch.v1`
  (`schemas/semantic-distillation-candidate-batch.schema.json`) preserves the
  request and raw provider result, plus the trusted source snapshot, immutable
  candidate envelopes, separate unchanged canon layer, authority constants, and
  validation/replay digests. Its optional body-free `candidateAudit` accounts
  for structurally valid provider candidates excluded because a quote was absent
  or ambiguous; it stores only candidate/quote digests, field roles, reasons,
  counts, and explicit non-promotion facts.

Every sealed candidate contains:

- enduring candidate and immutable revision IDs plus a stable candidate key;
- one of `entity`, `relationship`, `causal`, `chronology`, `reader-effect`, or
  `world-system`;
- one of `supported`, `conflicting`, or `insufficient-evidence`, with the
  corresponding evidence/counterevidence/evidence-gap requirements;
- subject, predicate, optional/required object, alternatives, and confidence;
- an inspection-scope anchor and all evidence/counterevidence anchors, each
  bound to the exact hierarchy unit and manuscript version with both local and
  manuscript offsets, quoted text, quote digest, and source digests;
- request/result, provider, adapter, model, prompt, and distiller provenance;
- `disposition: candidate`, `canonStatus: not-canon`, and an envelope digest.

The trusted sealer accepts an anchor only when its quote occurs exactly once in
the selected source unit. It derives all offsets, IDs, source bindings, and
digests mechanically. A missing, repeated, stale, cross-project, cross-version,
or hierarchy-drifted quote fails before storage. Batch replay repeats those
checks against the stored manuscript unit and must reproduce the sealed replay
digest.

The append-only store adds one immutable batch, its candidate revisions, and a
lineage event. A candidate's human review is a separate strict linear chain.
The allowed decisions and projected statuses are:

| Decision | Review projection | Canon effect |
| --- | --- | --- |
| `confirm-candidate` | `confirmed-candidate-not-canon` | none |
| `reject` | `rejected` | none |
| `defer` | `deferred` | none |
| `needs-revision` | `needs-revision` | none |

Every decision requires a rationale and the expected current decision ID; a
stale parent is rejected without a write. Recovery validates all batch,
candidate, source, and review-lineage records read-only. This plane exposes no
canon promotion, accepted-head write, prose rewrite, external mutation, or
Avatar participation.

### Incremental semantic projection

`hapa.semantic-distillation-incremental-plan.v1` is a digest-sealed comparison
between an ancestor base version and one immutable target version. Its reuse
identity deliberately excludes hierarchy IDs and offsets: exact unit type,
title, content digest, and a radius-one dependency-neighborhood digest permit
stable matching across versions while a local edit invalidates the changed unit
and its immediate neighbors. More than one exact source match is ambiguous and
therefore recomputes.

`hapa.semantic-distillation-incremental-run.v1` accounts for every planned unit
as `reuse` or `recompute`. Reuse is permitted only from an existing immutable
batch that passes deterministic replay. Trusted code reseals the exact raw
semantic material against the target hierarchy binding and records a
`hapa.semantic-distillation-reuse-lineage.v1` envelope containing source and
target batch/version/unit/digest bindings plus every source-to-target candidate
revision mapping. It explicitly records no provider invocation and no semantic
recompute. Human review decisions are not inherited because target candidate
revisions are new review subjects.

All recomputed and resealed batches plus the run envelope append in one database
transaction. Run rows, batches, candidates, and events are append-only; replay
and recovery are read-only. The run can feed current-version Card Answer,
Storyboard, and causality views, but it never promotes canon, changes the
accepted head, rewrites prose, or proves Avatar participation. See
`schemas/semantic-distillation-incremental-plan.schema.json` and
`schemas/semantic-distillation-incremental-run.schema.json`.

## All-Card answer coverage

The all-Card engine creates enduring but supersedable `card-answer` assertions
for exactly 160 current Wisdom Card revisions. It is distinct from the heuristic
per-Card rows produced by baseline extraction and from a one-to-three-Card
protocol run.

Its six machine contracts are:

- `hapa.card-answer-coverage.v2`
  (`schemas/card-answer-coverage.schema.json`) is the strict current-revision
  read projection. It carries the exact ordered 160-Card revision set and its
  digest, five reconciled projection statuses, body-free stale-answer identity,
  evidence/quarantine/provider provenance, exact facets, priority policy, and
  read-only authority.
- `hapa.card-answer-coverage-query.v1`
  (`schemas/card-answer-coverage-query.schema.json`) closes status/view and
  activation-bundle/Deck/Subdeck/canonical-tag filters. `unknown` resolves only
  to `insufficient-evidence`.

- `hapa.card-answer-coverage-plan.v1`
  (`schemas/card-answer-coverage-plan.schema.json`) binds the complete catalog
  and Card-revision-set digests, manuscript/accepted-head and hierarchy scope,
  one or more provider requests, a plan digest, and append-only/no-mutation
  authority.
- `hapa.card-answer-request.v1`
  (`schemas/card-answer-request.schema.json`) carries one partition of one to
  forty Card snapshots, one to sixteen bounded non-overlapping source units,
  candidate-only semantic navigation, exact provider/model/prompt/tool-policy
  expectation, and request/scope digests.
- `hapa.card-answer-provider-result.v1`
  (`schemas/card-answer-provider-result.schema.json`) allows only semantic
  answer fields and verbatim unit quotes for every requested Card.
- `hapa.card-answer-provider-invocation.v1`
  (`schemas/card-answer-provider-invocation.schema.json`) seals one request's
  trusted result, provider/adapter/model versions, distinct canary artifact,
  no-tools execution, result digest, timestamps, no-mutation authority, and a
  body-free per-answer evidence-quarantine audit.

Every answer contains its Card/revision ID, answer, applicability rationale,
confidence, one or more alternatives, and one evidence status:

| Status | Evidence | Counterevidence | Evidence gap |
| --- | --- | --- | --- |
| `supported` | at least one exact quote | none | null |
| `conflicting` | at least one exact quote | at least one exact quote | null |
| `insufficient-evidence` | none | none | required text |
| `not-applicable` | none | none | null |

`not-yet-evaluated` is not a provider answer status. It is a v2 projection
status for a current Card/manuscript binding with no current answer. Missing and
stale records both project this status, but stale rows retain only their stored
semantic revision, manuscript version, Card revision, and reason codes—never a
stale provider body. Consequently `coverageStatusCounts` always sums to the
exact current 160-Card revision set while `statusCounts` remains the four-status
compatibility count over current provider answers.

The first-class `unknown` view contains `insufficient-evidence`. Coverage debt
contains Unknown plus not-yet-evaluated. The exploration queue orders
conflicting evidence and trusted evidence quarantine before those exploratory
rows; its contract fixes `explorationMayDisplaceUrgentDefects: false`.
Deck/Subdeck filters preserve exact source labels, tag filtering uses frozen
canonical IDs, and bundle filtering uses only explicit current-revision
Registry membership. Label-only bundles yield zero rows and no inferred
fallback.

The `hapa.card-answer-canary.v1` readiness artifact independently demonstrates
all four statuses against a fixed fixture, exact unique citations, complete
current-revision bindings, and no tools. Card/routing, semantic-distillation, or
Storyboard verification cannot substitute for it.

Trusted code—not the provider—resolves quote offsets/digests and revalidates the
accepted head, hierarchy projection, source scope, catalog/Card revisions,
request partitions, invocation/runtime provenance, and linear semantic parents.
All requests and all 160 unique Card/revision identities must pass before one
`hapa.semantic-output-batch.v1` append occurs. Missing/repeated answers, drift,
stale parents, or invalid invocation provenance remain zero-write failures.
Evidence failures are isolated per answer: the raw quote and provider prose are
not promoted, the Card receives trusted zero-confidence
`insufficient-evidence`, and valid answers survive in the same atomic 160-Card
batch. `answerAudit` and per-Card `evidenceValidation` preserve only digests,
reason codes, counts, and explicit non-promotion flags. A later valid run appends
one new revision per Card and moves only the rebuildable current pointers.

Coverage projects status and quarantine/rejection counts, filtered items, missing Card IDs, and stale
Card/manuscript bindings. Every answer is `provider-inference`, `not-canon`, and
`not-invoked` for Avatar participation. Coverage cannot mutate accepted prose,
canon, human decisions, or external state.

## Avatar executor binding and job ledger

The executor adds two closed public contracts while reusing the provider-neutral
Avatar request/response contracts for the semantic result itself.

`hapa.avatar-executor-binding.v1`
(`schemas/avatar-executor-binding.schema.json`) is one immutable revision in the
binding between identity, role, and runtime. Its stable `bindingKey` is derived
from the exact resolved Registry actor ID plus the separately assigned Studio
role. Each revision records:

- immutable binding/revision/parent identity and `active` or `disabled` state;
- the Registry actor and role without permitting a `role-template:*` identity;
- one `hermes-api-server-profile`, credential-free loopback endpoint, expected
  model, and concrete provider/model versions;
- the Registry node, event sequence, sealed record digest, and exact advertised
  capability/version that made the actor eligible;
- deny-by-default tool policy, explicit allowed toolsets, the complete forbidden
  set, and `externalMutation: false`;
- the exact hardened-profile attestation: dedicated profile, no MCP, verified
  plugin suppression, and SHA-256 configuration digest;
- recording actor and time.

Current built-in roles default to no allowed toolsets. Only the opt-in read-only
`clarify` and `session_search` toolsets are schema-valid. A disable action
appends a child revision; it does not edit or delete the active revision.
Registry resolution remains eligibility evidence, and a valid binding remains
execution eligibility—not participation.

`hapa.avatar-executor-job.v1`
(`schemas/avatar-executor-job.schema.json`) is the current projection of one
immutable invocation. It records the invocation and job IDs; its exact binding
revision; remote run and stable executor-session IDs; bounded timeout and
`none`/`explicit-only` fallback policy; creator/time; current state and terminal
flag; last event sequence/digest; safe error; and nullable sealed output. States
are `queued`, `running`, `waiting-for-approval`, `cancel-requested`, `completed`,
`failed`, `cancelled`, and `timed-out`.

The underlying `avatar_execution_jobs` row preserves the complete validated
`hapa.avatar-provider-request.v1` and its digest. State changes never update that
row. Instead, every local or remote observation appends an event containing:

```text
event_id / job_id / monotonically increasing sequence
event_type / public payload
parent_digest / event_digest
actor_id / created_at
```

Event keys make repeated remote observations idempotent, and each digest covers
the job, sequence, type, payload, parent, actor, and time. Hermes
`reasoning.available` content is not part of the public payload: only bounded
availability metadata is retained with `contentPersisted: false`. Pending
approval may append only a one-run `once` or `deny` decision; cancellation and
timeout append explicit non-success events. The executor appends no event that
claims fallback execution and never launches one implicitly.

At most one `avatar_execution_outputs` row may exist per job. It contains a
fully validated `hapa.avatar-provider-response.v1`, its response digest, the
trusted sealer identity, and seal time. Before that row is written, trusted code
revalidates accepted-head identity, exact source evidence, tool use, concrete
runtime provenance, proposal-only disposition, and no accepted-head/external
mutation. Only the subsequent completion event may record
`avatarParticipation: verified-executed`. A remote completion whose output does
not pass these checks appends `invoked-output-rejected` and leaves no sealed
output; a merely running, failed, cancelled, or timed-out job is likewise not
participation.

SQLite triggers prohibit update or deletion of binding revisions, jobs, events,
and outputs. Read-only replay verifies the event parent-digest chain and, when
present, the sealed response digest. The executor never promotes canon, moves
the accepted manuscript head, mutates another service, or silently substitutes
another profile/provider.

## Observable Avatar Council roster and seal

`hapa.avatar-council.v1` (`schemas/avatar-council.schema.json`) is the current
projection of one immutable one-to-three-seat roster over existing Avatar
executor jobs. The creation request accepts only an ordered `jobIds` array;
primary, companion, and sentinel positions are derived from that order. Every
seat records and keeps distinct its Registry actor, logical role, Card role,
Card revision, job, invocation, executor session, provider/model/capability,
status, duration, safe failure, start-authority audit, executor replay, and
independent sealed provider result.

All seats must bind the same project, accepted manuscript base, Context Packet,
and mode while using distinct Registry actors, jobs, invocations, Cards, and
Card roles. A deterministic `dissent` projection compares completed literal
positions without averaging, ranking, accepting partial results, or selecting a
Creative Director decision.

Council creation and sealing are separate append-only events with independent
default-deny Tool Authority decisions. `hapa.avatar-council-replay.v1`
recomputes the definition, event chain, ordered seat/job/invocation/result
digests, dissent digest, and Council seal. A Council seal cannot exist unless
every seat replays as `verified-executed`, every provider response remains
valid and independently sealed, all result digests are unique, and the exact
accepted head remains current. Update and deletion triggers protect both
Council and seal rows.

The related closed contracts are
`schemas/avatar-council-create-request.schema.json`,
`schemas/avatar-council-seal-request.schema.json`,
`schemas/avatar-council-list.schema.json`, and
`schemas/avatar-council-replay.schema.json`. Synthetic test fixtures do not
establish that a real Avatar participated.

## Semantic assertion batch

`hapa.semantic-output-batch.v1` is the shared candidate-record contract for
claims, relationships, and Card answers. Every assertion carries:

- an enduring `semanticId` and immutable assertion identity fields;
- a project, manuscript version, subject, predicate, and typed details payload;
- exact source and counterevidence anchors with manuscript/chunk digests,
  global offsets, quoted text, and quote digest;
- truth status, confidence, and explicit alternatives;
- concrete actor/provider invocation, with an Avatar registry binding only when
  an Avatar was actually resolved, plus model, prompt, tool policy, execution
  timestamps, and accepted-head provenance;
- a nullable parent revision for strictly linear supersession.

The database-bound validator rechecks all identities, digests, offsets, quoted
text, Card revisions, relationship endpoints, accepted head, and parent before
any write. Invalid or fabricated anchors fail with zero durable mutations.
Successful appends create one immutable `semantic_batches` row, one new
`semantic_assertion_revisions` row per assertion, and one lineage event per
revision. `semantic_assertions` is only the rebuildable current-head pointer;
history is never edited or deleted.

The machine contract is `schemas/semantic-output-batch.schema.json`. Passing it
proves record integrity, not literary truth, human acceptance, canon status, or
verified Avatar participation.

## Health projections

Card health is rebuilt from cases: trigger precision, diagnosis confirmation,
adoption, intervention success, mean net gain, regression rate, confidence
calibration, redundancy, and cost-to-gain. Percentiles require at least eight
comparable cases; definition changes should normally wait for at least ten
applicable runs and cite the supporting cases.

## Card lifecycle governance

`hapa.card-governance-event.v1` is the immutable lifecycle decision record for
one exact Card revision. Status is `draft`, `active`, `deprecated`, or `retired`;
versions use strict `MAJOR.MINOR.PATCH`. Every event records an explicit human
approval. Every post-registration action, and therefore every definition
change, cites one or more sealed Experience-v2 events or immutable governance
cases bound to the exact prior Card revision. A definition change also names a
direct child current revision and an exact major/minor/patch bump.

The event chain, not a mutable status row, is authoritative. Draft revisions do
not displace an already active pointer. Retirement and supersession are terminal;
the exact Card and revision remain queryable but are excluded from the default
`hapa.card-governance-routing.v1` projection. Explicit Card-ID retrieval may
return a noncurrent revision with that disposition disclosed. See
`docs/CARD_GOVERNANCE.md` for commands, persistence, ownership, and the verified
semantic-router migration boundary.
