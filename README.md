# Hapa Wisdom Studio

<!-- HAPA_ECOSYSTEM_CONTEXT_START -->
## Hapa ecosystem context

Unless this repository explicitly declares a narrower, evidence-backed maturity for a particular capability, treat its Hapa-facing work as **First Pass / Prototype Stage**. Interfaces and workflows may change. There is no general promise of stability, compatibility, uptime, production support, or fitness for a particular use. A label such as **Core** describes current ecosystem importance, not production readiness; a declared release, verified state, MVP, scaffold, or archive status applies only to the named surface and supporting evidence.

Use Hapa as an artist kit. Apps and nodes are work surfaces or specialized paints; Cards and Decks are reusable swatches, recipes, constraints, and remembered techniques; agents are paintbrushes that apply and combine them; Hapa protocols keep the canvas attributable, bounded, and reversible. Start from the closest existing app, Card, agent pattern, or protocol as a **jump-off point**, adapt that pre-existing wisdom to the new problem, verify the result, and preserve source ownership, custody, licenses, attribution, and lineage.

Calder welcomes **for-profit and nonprofit teams and organizations** to suggest a clearly attributed ecosystem presence, service integration, public-interest pilot, connector, Card/Deck, agent route, or future decentralized-commerce experiment. This is an open invitation to explore, not a promise of partnership, acceptance, compatibility, decentralization, funding, commerce capability, or commercial outcome. Canonical guidance: `$HAPA_FRONT_DOOR_ROOT/docs/ECOSYSTEM_STAGE_AND_PARTICIPATION.md` ([public copy](https://github.com/calderwong/hapa/blob/main/docs/ECOSYSTEM_STAGE_AND_PARTICIPATION.md)).
<!-- HAPA_ECOSYSTEM_CONTEXT_END -->

## Place in the Hapa artist kit

Wisdom Studio is the writing and narrative-revision work surface in the kit. Its
specialized paint is the 160-card Hapa Wisdom catalog; its paintbrushes are
bounded human, provider, Hermes, and Avatar-Council workflows that must record
who acted, which evidence they used, and what authority they had.

| Question | Truthful answer |
| --- | --- |
| Best jump-off point for | Card-guided manuscript analysis, story-state review, storyboarding, exact-span rewrite proposals, and recorded creative Experience. |
| Inputs it may use | Explicit human Context + Writing, the source-labeled Wisdom catalog, accepted story records, and separately verified provider or Registry/Hermes participation. |
| Records it owns | Projects, manuscript/story-state revisions, Card runs, proposals, evidence anchors, transactions, and Card Experience created here. |
| Neighboring Hapa capabilities | Anvil may evaluate exported Cards; Agent Registry may resolve identities; Hermes may execute a bounded job; Lore may receive an approved lesson; Overwind is the future acknowledged subscriber for published Card events. |
| What it does not own | A provider's model or service, an agent's identity registry, Hapa-wide canon, or Overwind subscriber truth. |

**Current state:** `working-mvp` applies to the local surfaces and verification
evidence described below. The Overwind publication adapter is still planned.
Deterministic scaffolds are not semantic conclusions, configured actors are not
proof of participation, and no proposal changes accepted prose or canon without
the separately documented human decision.

Hapa Wisdom Studio is a local-first, Card-guided Writer's Studio for using the
160-card Hapa Wisdom catalog with novel-scale writing. It accepts Context +
Writing through the UI, API, or CLI; prepares source-labeled candidates and
durable story records; validates explicit human Card candidates or asks a
currently verified provider to nominate zero to three Cards from the complete
catalog; runs separately verified, exact-evidence semantic distillation over
stable manuscript units; can atomically answer all 160 Cards against bounded
writing; generates Card-guided proposed Storyboards, Scene Cards, and Beats;
can generate currently verified provider-backed prose alternatives only inside
an accepted transaction's exact current Patch Preview spans and seal each on an
inert peer branch; can preserve any one of those exact alternatives as an
append-only editable proposal whose revisions remain confined to the original
source slots and isolated peer branches; runs an append-only, evidence-anchored Continuity Sentinel
across eleven modular story-state and canon domains before any generated branch
can become eligible for a separate human merge review; records explicit human partial acceptance across exact Patch
Preview operations without erasing discards or changing the source; maintains durable revision histories; can bind an exact Registry identity
and writing role to one hardened Hermes profile for bounded Avatar execution;
orchestrates six distinct Evaluate, Recommend, Enhance, Storyboard, Generate,
and Update contracts with append-only receipts and fail-closed authority;
packages evidence and revision handoffs; and appends durable outcomes back to
each Card as Experience.

This repository is a working MVP and the canonical origin writer for its
project, manuscript, story-state, card-run, revision, evidence-anchor, and
experience records.

## Documentation by audience

Start with the [release documentation index](docs/RELEASE_DOCUMENTATION_INDEX.md).
Operators use [RUNBOOK.md](RUNBOOK.md); authors use
[AUTHOR_GUIDE.md](docs/AUTHOR_GUIDE.md); agent integrators use
[AGENT_INTEGRATION_GUIDE.md](docs/AGENT_INTEGRATION_GUIDE.md); API/CLI/UI and
schema consumers use [API_CLI_UI.md](docs/API_CLI_UI.md) and
[SCHEMA_CATALOG.md](docs/SCHEMA_CATALOG.md); recovery work uses
[RECOVERY_GUIDE.md](docs/RECOVERY_GUIDE.md); contributors use
[CONTRIBUTING.md](CONTRIBUTING.md). The in-app **Guide** exposes this public
allowlist read-only with source-relative provenance and SHA-256 digests.

## What works now

- Imports all 160 cards from `hapa_card_catalog.csv` without rewriting the
  original source.
- Publishes the frozen `hapa.source-registry.v1` mapping for S1–S6, exact
  report-section and report-local opaque-citation locators, deterministic
  replay, and path-safe Card provenance without exposing custody paths.
- Imports native Codex history into content-addressed local witnesses and
  append-only logical occurrences with versioned redacted representations.
  Evidence Capsule v2 seals exact text spans or JSON data paths to immutable
  revision, transformation, actor, source-time, realm, timeline, and access
  boundaries. Typed candidate reconciliation keeps claims, beliefs,
  hypotheses, unknowns, bounded absences, conflicts, and supersession distinct;
  it cannot change accepted prose, canon, or an external system. See
  `docs/MEMORY_EVIDENCE_RECONCILIATION_2026-09-19.md`.
- Inventories accessible provider-history stores without returning bodies or
  paths, distinguishes implemented, accessible-but-unsupported, and unavailable
  sources, and measures a bounded real Codex import/replay sample before any
  larger pilot. See `docs/MEMORY_HISTORY_INVENTORY_2026-09-20.md`.
- Publishes the replayable `hapa.wisdom-tag-registry.v1`: 387 exact source
  labels across 906 Card mentions, 383 canonical tags after four explicitly
  audited inflection redirects, original-label recovery, opaque row/field
  locators, and read-only category/family/tag facets in the Wisdom Library.
- Publishes the frozen `hapa.wisdom-subdeck-learning-taxonomy.v1` over all 140
  exact source Subdeck labels and all 160 Cards: five learning tracks, twenty
  primary families, and twelve secondary facets with explicit origin-writer
  curation, deterministic replay, and no relabeling or inferred fallback.
- Classifies all 278 source relationships in a provenance-bearing registry:
  58 hard `requires`, 10 recommended prechecks, 72 informs, 20 protects, 6
  related, and 112 reciprocal-system edges. The requires subset is a verified
  depth-three DAG; all 26 cyclic components are reviewed and nonblocking.
- Governs Card lifecycle through append-only, hash-linked events with strict
  `MAJOR.MINOR.PATCH` versions, `draft` / `active` / `deprecated` / `retired`
  status, exact prior/current Card revisions, immutable Experience/case evidence,
  explicit human approval, terminal retirement/supersession, and a core routing
  projection that excludes noncurrent Cards unless their IDs are explicit.
- Publishes the activation-bundle source correction—26 claimed, zero defined,
  three label-only—and fails closed instead of inventing Card membership.
- Creates a persistent Project Constitution that protects audience, genre,
  canon, voice, ethics, non-goals, and final authority.
- Imports UTF-8 Markdown/plain-text manuscripts and creates stable chunks for
  long-form work.
- Imports bounded operator-owned DOCX, EPUB, Fountain, Final Draft FDX, and
  Scrivener projects through the local CLI, normalizes their headings and text
  into the same immutable manuscript pipeline, reports unsupported constructs,
  and records original-source digests without rewriting the source. See
  `docs/FORMAT_ADAPTERS.md`.
- Runs isolated, body-free synthetic release benchmarks at 50,000, 150,000,
  and serial-scale 500,000 words. The suite measures import, hierarchy query,
  full and incremental planning, representative replay/recovery, memory,
  database, and content-artifact growth without a real model or private prose.
- Derives heuristic, source-labeled Scene, Character, Plot, Timeline, and 160
  per-Card answer candidates. These are extraction aids, not semantic findings.
- Plans provider-backed semantic extraction over stable book, part, chapter,
  scene, beat, or span units. Oversized requested units are represented by
  bounded Beat descendants, or Span descendants when no Beats exist; one
  selected unit produces one provider invocation with no deterministic fallback.
- Evaluates caller-supplied synthetic semantic-extraction suites through one
  deterministic, fail-closed quality harness and publishes a digest-pinned,
  body-free repository self-check with authenticated API/CLI replay. Reference
  PASS is explicitly not active-model, provider, manuscript, or Avatar
  certification.
- Seals provider-proposed entity, relationship, causal, chronology,
  reader-effect, and world-system findings to exact, uniquely occurring source
  quotes and concrete provider, adapter, model, and prompt versions.
- Stores those findings in a candidate-only human review queue. Review decisions
  append as `confirm-candidate`, `reject`, `defer`, or `needs-revision`; even a
  confirmed candidate is explicitly `confirmed-candidate-not-canon`.
- Unifies every immutable Story Object revision, relationship or claim
  assertion, provider-distillation candidate, Card-answer assertion, and
  review-derived candidate in one cross-object Semantic Review Workbench. A
  human can accept, reject, correct, merge, split, or supersede exact revisions
  through the keyboard-accessible UI, authenticated API, or JSON CLI. All three
  surfaces append the same hash-linked lineage; discarded and transformed
  candidates remain recoverable, while Story Objects, semantic sources, Card
  answers, canon, and the accepted manuscript head remain untouched.
- Plans bounded provider requests across exactly 160 current Card revisions,
  requires one of `supported`, `conflicting`, `insufficient-evidence`, or
  `not-applicable` for every Card, and atomically appends the complete
  exact-evidence coverage only after every request validates.
- Projects all 160 current Card revisions through strict coverage, Unknown,
  Coverage debt, and urgent-defect-first exploration views. Missing/stale
  answers remain explicit `not-yet-evaluated`; exact bundle/Deck/Subdeck/tag
  facets never guess membership; accepted evidence and body-free quarantine /
  provider provenance are visible without rejected provider text.
- Uses a separately verified Card-guided Storyboard provider to combine selected
  hierarchy units, non-rejected semantic candidates, sealed Card protocol runs,
  and current Characters into proposed Storyboard, Scene Card, and Beat
  artifacts with causal links, explicit unknowns, and separate alternatives.
- Creates, lists, inspects, revises, decides, replays, and recovers durable
  Storyboard, Scene Card, and Beat artifacts without moving the manuscript head.
- Projects every active Scene and Beat into a source-synchronized reverse
  outline with visible goal, conflict/pressure, decision/change, residue, and
  reader yield. Drag, keyboard, and button reordering create only explicit,
  append-only, reversible branch plans bound to exact version, hierarchy, unit,
  Unicode-offset, and digest lineage; they never move prose or the accepted head.
- Runs an ordered six-pass revision gate from whole-story architecture through
  line proofing. It appends eligible, deferred, blocked, or explicitly
  human-authorized bounded-experiment decisions; it never applies a suggestion
  or changes manuscript, accepted-head, canon, provider, or Avatar state.
- Turns any sealed BranchDiff into an exact, append-only patch impact preview.
  Humans can select or exclude every immutable prose span and append modular
  Story Object payload proposals while reviewing independently derived
  Character, Scene, Thread, Timeline, Knowledge, World, and Continuity
  dependencies. Forbidden operations, stale bindings, and overlaps fail closed;
  the preview never creates a trial, applies prose, or moves the accepted head.
- Records genuine partial human decisions over one exact current Patch Preview:
  every operation is explicitly accepted or discarded, at least one prose span
  must take each disposition, every discard remains visible in one bounded local
  follow-up record, and the accepted subset is projected read-only for exact
  comparison. The source BranchDiff can no longer be accepted directly; a new
  derived BranchDiff and a separate exact human accepted-head decision are
  required. UI, authenticated API, and JSON CLI share create, revise, historical
  read, replay, and recovery behavior. No provider or Avatar participates. See
  `docs/PARTIAL_MERGE.md`.
- Generates one to three genuine provider-backed prose alternatives only after
  a human accepts a Card revision plan and selects exact current Patch Preview
  spans. Every protected invariant is bound to exact outside-span manuscript
  quotes; trusted reconstruction proves all other regions unchanged and seals
  each distinct result on an inert peer branch. Provider/model participation is
  explicit, Avatar participation remains `not-invoked`, and semantic quality,
  continuity, merge, canon, and accepted-head authority remain separate. The
  Changes UI, authenticated API, and JSON CLI share template, generate, list,
  inspect, replay, and recovery behavior. See `docs/WRITER_GENERATION.md`.
- Preserves one exact sealed Writer alternative as a durable editable proposal
  root with its accepted base, BranchDiff/Patch Preview target, Card and protocol
  evidence, semantic digests, provider/model invocation, and exact Enhance or
  Generate Mode receipt. Humans can append full exact-slot edits or explicit
  rollback pointers; trusted reconstruction creates a fresh inert peer branch
  and proves all outside text unchanged. Edited projections never impersonate
  Writer output or silently become Continuity Sentinel eligible. The Changes
  UI, closed authenticated API, and JSON CLI share capture, edit, historical
  inspect, replay, and audit-only recovery behavior. Merge, apply, accepted-head,
  manuscript-version, canon, Story state, Card Experience, external-write, and
  Avatar authority all remain false. See `docs/REWRITE_VARIANT_STORE.md`.
- Joins any current or historical Rewrite revision into one trusted read-only
  review containing its verified unified prose diff, live server acceptance
  gate, Continuity Sentinel result, semantic-impact and supersession projections,
  affected Story Objects, Writer/Card/Mode/provider provenance, and Tool Authority
  decision state. Missing or ambiguous required lineage fails closed; unperformed
  assessment remains explicit. The Changes UI, authenticated API, and JSON CLI
  consume the same aggregate and expose no merge or apply control. See
  `docs/REWRITE_REVIEW.md`.
- Assesses every exact Writer variant after generation across Character,
  relationship, world, timeline, inventory, injury, ability, knowledge,
  promises/open loops, causality, and canon constraints. Each full revision
  binds the Writer variant, BranchDiff, Patch Preview, accepted Revision
  Transaction and base, selected sealed Card runs, current constitution, exact
  evidence, and every Writer operation. Trusted thresholds block critical/high
  defects, unresolved canon, and orphan propagation; a pass only unlocks a
  separate authenticated human merge decision. UI/API/CLI share template,
  append, historical read, list, replay, and recovery behavior. No Sentinel
  operation mutates prose, Story Objects, canon, Card Experience, the accepted
  head, external systems, provider state, or Avatar participation. See
  `docs/CONTINUITY_SENTINEL.md`.
- Runs append-only, audience-matched blind A/B evaluation over two pinned
  manuscript versions or bounded ranges. Four human reader roles score opaque
  samples with exact-quote evidence; the mapping is delayed until explicit
  sealing, and evaluation never accepts or applies a revision. Provider-model
  readers fail closed until a trusted sealed invocation verifier is integrated.
- Exposes six distinct creative-work contracts through Mode Studio, the
  authenticated API, and JSON CLI. Evaluate and Recommend cannot rewrite;
  Storyboard creates proposed architecture; Enhance and Generate create only
  inert exact-span variants; Generate cannot merge; and Update requires one
  exact Patch Preview proposal, revision, and digest before it can record an
  inert human selection. Every successful dispatch receives an append-only,
  replayable receipt, while accepted-head and canon authority stay separate.
  See `docs/MODE_ORCHESTRATOR.md`.
- Enforces one closed, positive-only Tool Authority policy across Mode runs,
  revision branches, bounded diff and rollback proposals, accepted-head
  decisions, partial selections, and every Hermes write. Read, propose, branch,
  merge, publish, and external mutation
  remain distinct; unknown grants default deny. Every reached allow or deny is
  appended to a digest-linked body-free audit, while publish and external
  mutation require exact fresh one-time human authorization. The Experience UI,
  authenticated API, and JSON CLI share inspection, replay, and read-only
  recovery. See `docs/TOOL_AUTHORITY.md`.
- Migrates legacy regex/tag-match Story Objects and Card answers without
  rewriting or relabeling them. A human explicitly pairs one exact legacy
  revision with one exact current provider-backed semantic revision; the
  append-only ledger preserves both sides, projects mixed old/new projects,
  returns exact idempotent retries, fails closed on stale or ambiguous
  bindings, and rolls back by appending history. The Distill UI, authenticated
  API, and JSON CLI share template, projection, append, inspect, rollback,
  replay, and recovery behavior. See
  `docs/HEURISTIC_SEMANTIC_MIGRATION.md`.
- Shows Studio, Manuscript, Story World, Storyboard, Wisdom Library, Semantic
  Distillation, Card Reasoning Lab, Changes, Blind Review, Mode Studio, and
  Experience views in one browser workspace.
- Connects read-only to the loopback Hapa Agent Registry, reports its honest
  online/offline/disabled state, lists permission-filtered public agents, and
  resolves an explicit stable `agentId` against a separately requested logical
  role and required public capabilities.
- Appends explicit Registry-identity-and-role bindings to dedicated, no-MCP
  Hermes profiles; verifies loopback authentication, lifecycle capabilities,
  exact profile/model identity, and effective toolsets before invocation.
- Runs bounded Hermes jobs with persisted status and SSE events, human approval
  limited to `once` or `deny`, cancellation, timeout, sealed output, and
  read-only replay. Failed or rejected output never becomes Avatar participation,
  and no provider or role-template fallback runs implicitly.
- Removes deterministic keyword auto-routing. The deterministic path validates
  one to three explicit human Card candidates through the Card gates, or returns
  an honest `No Card` result when no candidates were supplied.
- Routes zero to three Cards semantically when a currently verified provider is
  selected. The provider sees all 160 Cards and must cite exact, uniquely
  occurring source quotes; the trusted router accounts for every Card and
  enforces evidence, scope, stage, dependency, Sentinel, activation-bundle, and
  proposal-only authority gates.
- Previews the same sealed Card route without writes through the Card Lab UI,
  authenticated `POST /v1/card-routes/preview`, and CLI `route-preview`.
- Seals deterministic Card Run evidence records for surviving explicit human
  candidates and produces one proposed Revision Transaction handoff.
- With an explicitly selected, current canary-verified production provider,
  executes each selected Card's claim, activation, evidence protocol, literal
  0/2/4 rubric, comparison, guardrails, bounded advice, preserve note, and
  success test; seals the validated result as `hapa.card-protocol-run.v1`.
- Records recommendations and decisions as append-only Card Experience.
- Validates a shared semantic-output contract for candidate claims,
  relationships, and Card answers, including exact manuscript/chunk anchors,
  alternatives, confidence, truth status, and full provider provenance.
- Persists accepted semantic batches as immutable, linearly superseded revisions
  with one append-only lineage event per assertion revision.
- Parses book/part/chapter/scene/beat/span boundary manifests with stable unit
  IDs and append-only, replay-verified manual split/merge corrections.
- Stages content-addressed bounded manuscript diffs on immutable branches and
  moves the accepted head only through an explicit human revision-control
  decision; legacy proposal decisions cannot carry replacement prose.
- Exposes exact patch-preview templates, metadata lists, full previews,
  append-only human proposal edits, and deterministic replay through the
  Changes UI, authenticated API, and JSON CLI. See `docs/PATCH_PREVIEW.md`.
- Seals exact Unicode evidence quotes against immutable owner, manuscript,
  snapshot, hierarchy, offset, and chunk digests. Deterministic rebases and
  authenticated-human reviews append separate records without moving the
  accepted head or owner; replay and project recovery are read-only.
- Exposes the same core behavior through authenticated API and JSON CLI.

## Source Registry and catalog re-import boundary

The source Registry is a read-only public projection over the pinned local
research corpus. `S1` through `S6` resolve to immutable `hapa-source://` URIs,
content digests, safe custody basenames, and exact bounded locators. The 478
report-local citation markers are indexed byte-for-byte, but their external
targets remain explicitly `unresolved-not-recoverable-from-pinned-corpus`.
Neither API nor CLI responses expose an absolute path or `file://` URI.

The authenticated API exposes `GET /v1/source-registry`,
`GET /v1/source-registry/entries/{sourceId}`,
`GET /v1/source-registry/citations/{locatorId}`, and the equivalent read-only
`GET /v1/source-registry/replay` or `/audit`. CLI parity is
`source-registry document|entry|citation|replay`; `audit` aliases `replay`.
Unknown IDs, custody drift, projection drift, and replay failure retain their
structured `source_registry_*` codes and fail closed.

Every live catalog import rebuilds and verifies this Registry before beginning
the Card transaction. An identical catalog re-import leaves all 160 current
Card revisions unchanged and appends no Card events. A future audited catalog,
relationship classification, or appended Registry version changes the Card
source digest: re-import then appends new Card revisions and advances only the
current-revision pointers while retaining historical revisions. Provider
canaries and later Card reasoning must bind the new current revisions; sealed
historical runs remain historical evidence. A changed v1 custody file or v1
projection is never treated as a revision—it blocks import until a new Registry
version is deliberately appended.

## Wisdom Tag Registry and canonical facets

The Tag Registry is a read-only, deterministically replayable projection of the
CSV `Group Tags`, `Deck`, and `Subdeck` fields. It preserves every one of the
906 tag mentions in source order with an opaque catalog locator and the exact
source label. The catalog proves 387 distinct source labels. V1 performs only
four reviewed singular/plural redirects, producing 383 canonical tag IDs; 242
canonical tags occur on exactly one Card. Twelve long-form acronym expansions
are curator-supplied query aliases and are never represented as source claims.

The five categories project exact Deck labels. The 140 families project exact
Subdeck labels and are browsing aids, not a claim that the source already
defines a consolidated writing taxonomy. Lookup and search have no fuzzy,
stemming, or guessed fallback: unresolved text remains unresolved and an
ambiguous resolution returns its candidates.

Authenticated API/CLI parity covers the Registry document; tag, category,
family, alias, locator, and per-Card projection lookup; exact resolution;
bounded search; and deterministic replay/audit. These reads use closed query
contracts, require empty request bodies, expose only opaque identifiers and
safe catalog metadata, and perform zero Studio database writes. The Wisdom
Library exposes the same canonical category/family/tag facets while continuing
to show each Card's original labels and order.

Catalog import verifies the source and Tag registries before its transaction.
The Tag Registry digest and each Card's tag-projection digest are part of the
Card source digest. Once a database has the current projection, an identical
re-import is revision-neutral. Migrating Cards imported before this contract,
or deliberately versioning the catalog/Registry projection, appends Card
revisions and advances current pointers while retaining all prior history.
New current-revision-bound canaries and Card work must use the new revisions;
sealed historical runs keep their original bindings.

## Subdeck learning taxonomy

The learning taxonomy is a separate, read-only curriculum projection over the
same pinned Card catalog. It preserves all 140 exact CSV `Subdeck` labels and
their source order. The five tracks, twenty primary learning families, twelve
secondary facets, placement rationales, and navigation order are explicitly
truth-labeled Hapa Wisdom Studio curation—not recovered catalog fields and not
replacements for the exact labels. Hapa Wisdom Studio retains authoring
custody; Hapa Anvil may consume the immutable envelope without becoming its
source authority.

The v1 taxonomy digest is
`ffaaaee56c2d0578c8a28df51df959974be319dab46516e08cfefa2eb9b6f55b`.
Authenticated API/CLI parity covers the whole document; track, family, facet,
exact-Subdeck, and per-Card lookup; and deterministic replay. Lookup is exact:
case changes, normalization, fuzzy matching, and guessed families fail closed.
Reads accept no query fields or request bodies, expose no absolute custody
path, and do not open the Studio database. The pinned desktop source root is
used internally by default and is never returned.

## Semantic extraction quality gate

The semantic quality surface turns the existing
`hapa.semantic-quality-suite.v1` harness into an authenticated API and JSON CLI
contract. Evaluation accepts exactly `{ "suite", "thresholds"? }`; the suite
must be `SYNTHETIC_PUBLIC`, independent of nonpublic material, and closed under
the repository schema. Reports are deterministic, digest-sealed, fail-closed,
and body-free: they contain aggregate and per-case metrics, coverage, issue
codes, explicit gates, and a separately labeled heuristic non-semantic
comparator, never manuscript text or exact quotes.

`GET /v1/quality/semantic-extraction/reference` evaluates the repository-owned
three-case synthetic self-check pinned to suite digest
`fe3563a7832bdcc5a7cf8e6dedf989990b2fa3cf67e0a0a9822d7cf9dae8d51d`
and report digest
`081d3f6c30ff831e22e9c09de34db07cf73183ae37eb2b1d3db4eb7544dc5a9f`.
`POST /v1/quality/semantic-extraction/replay` accepts exactly the loaded
`{ "report" }` and recomputes that built-in suite. Its closed replay envelope
sets `activeModelCertified` to `false`. A reference PASS proves only that the
repository harness, fixture, thresholds, and replay agree; it does not evaluate
or certify the selected provider, active model, a manuscript, production
semantic reasoning, or Avatar participation. Hapa Wisdom Studio owns the
reference evidence; Hapa Anvil may consume or evaluate it without becoming its
origin writer.

## Honest boundary

The built-in engine performs deterministic chunking, heuristic candidate
extraction, source-span matching, explicit human Card-candidate validation,
scoring scaffolds, and handoff packaging. It does not automatically route Cards
from keywords and does not pretend those mechanics are semantic distillation,
literary judgment, or Avatar reasoning. Without explicit `cardIds`, the
deterministic path returns `No Card` with `verified-provider-required`. With
explicit candidates, it tests them but does not claim semantic activation. The
built-in `evaluate` path prepares a Card evidence brief; no model or Avatar
participates, and no prose is generated.

Automatic semantic Card routing is a separate verified-provider path. Its
request contains a bounded source snapshot plus all 160 Card revisions. The
provider may nominate zero to three Cards only, with exact source quotes that
the trusted adapter proves occur uniquely. The sealed route includes a decision
for every Card, source and catalog digests, provider/model/version verification,
and scope, stage, typed dependency, Sentinel, activation-bundle, evidence, and
authority gates. Empty Card `unitTypes` or `stages` remain source gaps marked
`undetermined`; tags are never used to invent applicability. A provider-model
is recorded as `provider-model`, never as an Avatar.

Every route preview is read-only. A `No Card` run also creates no run, Card
Experience, Revision Transaction, Proposal, accepted-head change, or external
mutation.

Card relationship types are an explicit `curator-classified` layer over the
CSV's untyped source links, not recovered source fact. Every edge carries its
source/manifest hashes, rationale, curator, truth label, revision bindings, and
cycle/Sentinel disposition. Card revisions are append-only. Activation bundle
routing is unavailable until memberships and role eligibility are actually
curated; the 26 dependency components are never treated as bundles.

The Studio includes a provider-neutral runtime with a fixture-only fake adapter,
a native Ollama adapter, and a Hapa LLaDA adapter. It discovers models, checks
compatibility, and runs bounded structured-output canaries. A current production
selection may power semantic Card route preview and `evaluate` after the Card
and routing canaries pass. Semantic distillation has an additional, distinct
`hapa.semantic-distillation-canary.v1`: it must produce a supported causal
candidate from the fixed fixture, survive exact-source sealing, and replay to the
same digest. Card/routing verification may remain valid when that independent
distillation canary fails, but semantic extraction remains unavailable.

Production semantic-distillation runs fail closed at candidate granularity for
exact-quote errors. Exact candidates seal and commit atomically while absent or
ambiguous-quote candidates are excluded from the review queue and recorded in a
body-free digest/reason audit. An all-invalid response produces an audit-only
zero-candidate batch. No rejected quote is normalized, fuzzy-grounded, promoted
to a trusted anchor, or treated as canon; the capability canary remains strict
all-or-nothing.

Incremental semantic distillation compares immutable manuscript versions by
exact unit-content digest and an ID-independent radius-one dependency
neighborhood digest. A changed Scene therefore recomputes that Scene plus its
immediate predecessor and successor; farther exact matches reuse a prior
replay-verified batch by resealing its unchanged provider material to the new
version. Every reuse records explicit source-to-target candidate lineage and
`providerInvocationPerformed: false`. Duplicate matches fail closed to
recomputation. The complete target projection and one append-only run ledger are
committed atomically, while canon and the accepted head remain unchanged.

All-Card answers and Card-guided Storyboarding have their own independent
canaries. `cardAnswerCoverage` must demonstrate all four evidence states with
exact citations and current Card revisions. `storyboardGeneration` must produce
meaningful causal Beats with exact source, semantic-candidate, and Card protocol
provenance while preserving unknowns and alternatives. Another successful
provider canary cannot unlock either capability. The `storyboard` mode becomes
available only when that Storyboard canary is current; `enhance`, `recommend`,
`generate`, `update`, `comparative`, and `retrospective` remain unavailable.
Those generic Card Lab modes remain distinct from the implemented bounded
Writer operation, which requires its own canary, accepted Card plan, current
exact Patch Preview, and complete guard bindings. Unconstrained generation and
broader modular rewriting remain unavailable, and no provider verification
establishes Avatar identity.

Provider execution is proposal-only. The model supplies semantic judgments and
verbatim, uniquely occurring source quotes; it is never trusted to invent
hashes, offsets, internal IDs, or policy fields. Before a Card result is sealed,
the trusted adapter resolves and stamps exact quote offsets/digests, the literal
Card score anchor, bounded target, guardrail text, and protected invariants. The
Studio then revalidates those facts together with accepted-head identity, Card
revision, prompt/tool/model provenance, and no-mutation authority. The 1–3 Card
Council is written atomically; any failed Card leaves no partial run,
Experience, proposal, or transaction. The provider/model is recorded as such,
never as a resolved Avatar.

Every completed provider Council is deterministically synthesized before that
transaction. Scope, goal, evidence, mechanism, and true-tradeoff disagreements
remain unresolved and retain both sealed seats. The Studio never averages their
scores or selects the primary seat's action: all candidate actions remain
co-equal, non-value conflicts receive only a bounded experiment proposal, and
guardrail value conflicts route to `human:creative-director`. A malformed or
mismatched synthesis fails before any run, Card, Experience, proposal,
transaction, opportunity, or completion-event write.

After inference, the executor rechecks that the canary is still current and
that provider, model, and adapter IDs and concrete versions exactly match the
verified artifacts. Drift or expiry fails before any durable write. The sealed
record validator independently replays the closed provider/result contract,
source hashes and counts, Card/version bindings, participant truth boundary,
and both provider-response and record digests.

The semantic contracts, candidate store, and human review queue are implemented
as an origin-custody boundary. Database-bound validation rejects fabricated or
stale anchors, cross-project references, hierarchy drift, provider/model/version
drift, and forked review parents before writing anything. The trusted sealer—not
the model—stamps unit/manuscript offsets, source digests, IDs, and immutable
candidate envelopes from raw quotes. Stored batches and review chains can be
replayed or recovered read-only. These records are still candidates: contract
validity or `confirm-candidate` does not make a claim canon, change the accepted
manuscript, become an enduring 160-Card answer, or prove that an Avatar
participated.

## Sealed causality graphs

The Studio can append a project- and manuscript-version-scoped causal graph
over validated semantic records or explicitly sealed graph inputs. Typed nodes
distinguish causes, decisions, constraints, consequences, enabling conditions,
preventions, events, and states. Typed edges distinguish causal, decision,
constraint, consequence, enabling, prevention, and explicit `and-then`
relationships. `and-then` is always weak adjacency-only evidence; lexical or
manuscript order never becomes inferred causation.

Every node and edge carries sealed source and evidence-anchor digests plus
active hierarchy-unit and project-owned Story Object selection references.
Revisions form an immutable optimistic-parent chain. Replay recomputes records,
cycles, contradictions, propagation paths, selection indexes, and the first weak
or unsupported link; recovery is read-only. Graphs contain references and
digests, never raw manuscript prose, and remain candidate analysis: they cannot
write canon, move the accepted manuscript head, or claim Avatar participation.

## All-Card answers and Card-guided Storyboarding

Card-answer planning is read-only. It binds a manuscript version, accepted-head
digest, hierarchy projection, bounded non-overlapping source units, candidate
semantic context, the complete current Card-revision set, and the independently
verified provider/model. Cards are divided into closed requests, but coverage is
committed as one unit: every request and all 160 unique answers must validate
before the Semantic Ledger appends one revision per Card. Any missing answer,
stale Card or manuscript binding, invalid quote, or provider drift leaves no
partial coverage. Re-running against a later base appends new answer revisions;
history is not overwritten.

Each Card answer includes its exact Card revision, one of four statuses,
answer, applicability rationale, confidence, evidence gap when required,
alternatives, exact evidence, exact counterevidence, and complete provider
provenance. `supported` requires evidence and no counterevidence; `conflicting`
requires both; `insufficient-evidence` requires an explicit gap and no invented
quotes; `not-applicable` requires no quotes. The result is provider inference,
not canon or human acceptance, and performs no manuscript, external, or Avatar
mutation.

The read-only `hapa.card-answer-coverage.v2` projection adds a fifth coverage
state, `not-yet-evaluated`, without changing those provider statuses. Every
global count derives from the exact ordered 160-Card current-revision set and
its digest. Missing and stale answers are not counted as current; stale rows
retain only safe identity/reason metadata. `unknown` means exactly
`insufficient-evidence`; Coverage debt combines Unknown with not-yet-evaluated.
Exact activation-bundle, Deck, Subdeck, and frozen canonical-tag filters are
available in UI/API/CLI. Because current bundles are label-only, bundle filters
return zero rows and an honest diagnostic instead of inferred membership.
Conflicting and quarantined evidence remain ahead of exploration work, which is
contractually unable to displace urgent defects. The dashboard shows accepted
evidence, body-free quarantine audit, and concrete provider provenance, never
rejected provider text, canon/head mutation, or Avatar participation.

Card-guided Storyboarding starts from explicit current inputs: bounded hierarchy
units, non-rejected semantic-candidate revisions, one to three sealed Card
protocol runs, and current Character records. Its independent provider contract
may return up to three separate proposals. Storyboard values, Scene goal/
pressure/conflict/decision/state-change/residue/reader-yield fields, and Beat
goal/pressure/conflict/purpose/intent/action/obstacle/turn/decision/state-change/
residue/reader-yield fields are structured as either a grounded proposal or an
explicit unknown with an evidence gap. Exact source citations, semantic and
Card IDs, involved Character IDs, and acyclic causal links are validated before
the Studio appends proposed durable artifacts.

Generated alternatives remain separate and share explicit alternative-group
lineage. Generation never edits accepted prose or canon and records
`participantType: provider-model` with `avatarParticipation: not-invoked`.
Subsequent human decisions and revisions use the ordinary Storyboard workspace.

## Macro-to-micro revision passes

The Changes view includes a deterministic revision-pass workbench. A track is
bound to one accepted manuscript version, branch, and digest, then advances or
revisits only adjacent scales in this fixed order:

1. `macro-architecture` — premise, governing contracts, whole-story arcs, and
   world systems;
2. `story-sequence` — part, chapter, sequence, plot-point, timeline, and promise
   order;
3. `scene-design` — scene causality, choices, state changes, relationships, and
   knowledge state;
4. `beat-dynamics` — beat action, pressure, turn, decision, and residue;
5. `prose-shaping` — paragraph or bounded source-span flow, clarity, emphasis,
   and voice;
6. `line-proof` — sentence and phrase copyediting or proofing after larger
   choices settle.

Each suggestion names an exact current-head target and digest, an operation,
protected invariants, rollback reference, owner, and bounded action. Work native
to the current pass becomes an `eligible-proposal`. Work for a later, finer pass
is appended intact as `deferred` with its scheduled pass; it is never silently
discarded. Work belonging to a closed, coarser pass, outside the Revision
Transaction's allowed operations, or using a never-authorized operation fails
closed as `blocked`.

A cross-pass safe proposal can become an `exception-proposal` only when an
explicit human supplies a target- and operation-bound experiment, hypothesis,
stop rule, authorization time, and live expiration. An exception cannot
authorize applying, accepting, overwriting, deleting history, promoting canon,
external mutation, or Avatar invocation. Pass transitions require the expected
current transition ID and move one adjacent step at a time. If the accepted head
changes, evaluation stops until an explicit rebase appends a new policy snapshot.

Tracks, policy snapshots, transitions, evaluations, and decision chains are
append-only. Optimistic checks on the transition parent, decision-tail digest,
target digest, and accepted head reject stale work before any append. Replay
re-evaluates a stored request against its immutable policy and history; recovery
verifies every digest-linked chain read-only. The entire subsystem is
deterministic and proposal-only: it invokes no provider or Avatar and performs
no manuscript, accepted-head, canon, or external mutation.

## Opportunity workflow

The Changes view projects each Card-created opportunity through `observed →
eligible → queued → active → trial → validated`. `blocked`, `deferred`, and
`rejected` are persistent visible states, not deleted rows or hidden failures.
Every transition or author-priority change is a hash-linked append-only event;
the original observed ticket remains unchanged.

The server derives an exact narrative-unit key from the originating analysis
context and permits at most one `active` or `trial` ticket per unit. The next
action is selected deterministically from dependency-ready work: queued work
first, then author priority descending, then creation time. Starting a lower
ranked ticket or a second ticket for the same unit fails closed. Every mutation
requires the current tail-event digest, while read-only recovery replays all
event chains and reports WIP violations without repairing or deleting history.
This ordering workflow does not edit prose, move the accepted manuscript head,
mutate canon, certify literary quality, or claim genuine human review.

## Content-addressed artifacts and revision branches

Large manuscript snapshots and unified diffs can be stored as immutable,
content-addressed artifacts. SQLite retains only project-scoped references,
classification, byte counts, SHA-256 digests, and lineage. Reusing identical
bytes deduplicates the blob while preserving each distinct reference. Explicit
read, replay, project verification, and portable bundle export/restore all
recompute integrity before returning success; ordinary Card and Experience
events never embed a novel body.

Revision control binds every branch to an immutable accepted-head version,
digest, and baseline snapshot. A diff must name a linear parent, exact
Unicode-code-point scope, project-owned affected story objects, sealed target
snapshot, canonical unified-diff artifact, and structured semantic summary.
Out-of-scope changes, stale heads or branch tails, cross-project references,
tampered artifacts, and races fail closed. Creating a branch or diff creates at
most an unaccepted candidate version and never moves the accepted head.

Only `POST /v1/projects/{id}/revision-head/decisions` may append a new accepted
manuscript version. The server ignores request-supplied actors and attributes
the decision to the authenticated human operator; it compares both the expected
accepted head and expected decision-chain tail atomically. Rejecting a proposal
or proposing a rollback changes no prose. Accepting a diff or rollback
materializes a new accepted version, leaving every baseline, candidate,
artifact, proposal, and prior accepted version immutable and replayable. The
Changes UI exposes the same branch list, semantic effects, affected objects,
changed-span map, verified unified diff, written rationale, decision, and
recovery checks as the API and CLI.

## Whole-workspace backup and recovery

`workspace-backup` creates a sealed ZIP64 workspace archive from an online
SQLite snapshot plus every content-addressed artifact referenced by that
snapshot. The manifest records SHA-256 digests, a full-table row/digest audit,
SQLite integrity and foreign-key health, and explicit custody counts for
accepted heads, rejected decisions, source pointers, artifacts, and Experience
events. Verification recomputes all of those facts before restore writes
anything.

```sh
python3 -m hapa_wisdom_studio --db studio.sqlite3 workspace-backup create workspace.hapa-backup.zip --artifact-root artifacts
python3 -m hapa_wisdom_studio workspace-backup verify workspace.hapa-backup.zip
python3 -m hapa_wisdom_studio workspace-backup restore workspace.hapa-backup.zip fresh/studio.sqlite3 --target-artifact-root fresh/artifacts --rebuild-projections
python3 -m hapa_wisdom_studio --db studio.sqlite3 workspace-backup drill /tmp/hapa-recovery-drill --artifact-root artifacts
```

Restore is deliberately offline and fresh-destination-only: it never replaces
a live database, merges histories, or automatically rewinds data. Projection
recovery is separately bounded to rebuildable Card/Experience projections and
storyboard head pointers; it cannot change the accepted manuscript head.
Receipts set `qualityMeasured: false` because custody and integrity are not
literary-quality evidence.

### Project-scoped portable bundles

`project-bundle` carries one complete writing world rather than the whole
workspace. Private recovery bundles preserve the project’s used Cards, story
state, accepted/rejected cases, stable source IDs, lineage, manuscript bodies,
and artifacts. Public evidence bundles omit bodies, paths, artifact bytes,
credentials, provider configuration, and private titles and are deliberately
non-restorable. Settings previews the exact scope before download; offline
restore is fresh-destination-only. See `docs/PORTABLE_PROJECT_BUNDLES.md` and
`schemas/project-bundle-manifest.schema.json`.

## Agent Registry identity discovery

Hapa Agent Registry integration is implemented as a read-only discovery and
resolution boundary. The Studio accepts only a credential-free loopback origin,
probes the Registry's public health and authenticated capabilities, and reads
public agent and `hapa.registry-business-capability.v1` records. It never writes
Registry state.

Resolution requires an explicit stable Registry `agentId`, a separate logical
`role`, and optional required capability IDs. A matching active record produces
`actorId`, public capabilities, action/artifact types, Avatar status, and
Registry endpoint/version/check-time/record-digest evidence. The only authority
derived from an advertisement is `discovery`, under
`capability-advertisement-only`. `participationStatus: eligible-not-invoked`
means the actor is eligible for a later executor binding; it does not mean the
Avatar ran, reasoned, or changed writing. Analysis runs retain the original role
binding beside this resolution while `participants` stays empty and
`avatarParticipation` stays `not-invoked` until a concrete executor is invoked.

If the Registry is disabled, lacks local credentials, is offline, rejects
authentication, returns malformed/private fields, substitutes an identity, or
lacks a required capability, the result remains explicit and unresolved:
`actorId` is `null`, participation is `not-participating`, and no role-template
fallback is presented as an agent.

## Hermes Avatar executor

The optional Hermes adapter is implemented as an explicit, fail-closed executor
boundary. It does not turn every provider run, Registry identity, or roster seat
into an Avatar. One exact resolved Registry `agentId` plus one Studio `role` must
be bound to one credential-free loopback Hermes origin, one dedicated profile,
one expected model, and concrete provider/model versions. Bindings are
append-only revisions and require an operator attestation with
`dedicatedProfile: true`, `noMcp: true`, `pluginSuppression: "verified"`, and a
SHA-256 `configurationDigest`.

Tool authority defaults to deny with an empty role allowlist. A binding may opt
into only the supported read-only `clarify` and `session_search` toolsets;
terminal, filesystem, file, browser, web, code execution, delegation, MCP,
image, speech, and external mutation authority are forbidden. The readiness
probe also checks the responding Hermes lifecycle features, profile/model
identity, and currently enabled toolsets. A stale or unsafe binding, missing
token, offline endpoint, runtime mismatch, or excess toolset remains visibly
unavailable.

Jobs are immutable requests whose state is projected from digest-linked events.
The Studio can ingest Hermes SSE events, refresh status, respond to a pending
approval with `once` or `deny`, cancel a confirmed remote run, enforce its
declared timeout, and replay event/output digests without writing. It
deliberately discards chain-of-thought: a Hermes `reasoning.available` event is
retained only as metadata with `contentPersisted: false`.

Completion alone is insufficient. The Studio rechecks the accepted manuscript
head, normalizes exact source anchors, rejects unallowlisted tool use, validates
the complete proposal-only provider response, then writes one sealed output.
Only that final path records `avatarParticipation: "verified-executed"`.
Malformed, fabricated, or policy-violating output records
`invoked-output-rejected`; running, failed, cancelled, and timed-out jobs do not
claim participation. `fallbackPolicy` is recorded as `none` or `explicit-only`,
but the executor never silently launches a fallback.

## Observable Avatar Councils

An Avatar Council is an append-only, read-mostly projection over one to three
already-existing executor jobs. It exposes each seat's Registry actor, logical
writing role, Card role, provider/model/capability, lifecycle status, duration,
Tool Authority decision, independent output seal, safe failure, and literal
Card position. It does not bind, probe, start, approve, cancel, merge, apply, or
promote anything.

The Council enforces distinct jobs, invocations, Registry actors, Cards, and
ordered primary/companion/sentinel roles over one exact Context/base/mode. It
shows partial failures and deterministic dissent without averaging or choosing
a winner. A separate Council seal is allowed only when every seat independently
replays as `verified-executed`, has an exact allowed start-authority record and
a unique immutable result seal, and the accepted head is unchanged.

Use `avatar-council list|create|show|seal|replay` or the authenticated
`/v1/avatar-councils` routes. The Card Lab displays the same projection without
runtime controls. For terminal incomplete Councils, the separate recovery
workbench can link exact already-recorded replacement jobs into one append-only
successor, replay the lineage, and finish an interrupted local materialization.
It never launches or cancels Hermes, rewrites an attempt, or appends Card
Experience. Contract tests use a synthetic in-memory lifecycle only; they do
not establish real Avatar participation. See
[`docs/AVATAR_COUNCILS.md`](docs/AVATAR_COUNCILS.md) and
[`docs/AVATAR_COUNCIL_RECOVERY.md`](docs/AVATAR_COUNCIL_RECOVERY.md) for the
full truth and operator-authorization boundary.

## AI readiness

Readiness is server-owned and uses four explicit states: `deterministic`,
`provider-ready`, `degraded`, and `unavailable`. A configured provider name,
URL, open port, or health response is not enough to claim `provider-ready`; a
compatible adapter must pass a bounded structured-inference canary. Provider
checks advance independently through configured, reachable, compatible, and
verified facts. A current Card/routing canary unlocks semantic Card routing and
provider-backed `evaluate`. Semantic distillation unlocks only when the same
provider/model artifact also passes its distinct semantic-distillation contract,
exact-source sealer, and replay canary. All-Card answers and Card-guided
Storyboarding likewise unlock only through their own distinct current canaries;
the latter enables proposed artifact generation and the `storyboard` mode.
Bounded Writer generation unlocks independently through `writerGeneration` and
still requires an accepted Card transaction plus exact current Patch Preview
permissions. Generic Card Lab generation and broader modular rewriting remain
unavailable.

The separate Mode Orchestrator advertises contract readiness under
`operations.modeOrchestration.contracts`. Recommend and exact-target Update are
deterministic over sealed inputs. Enhance and Generate follow the bounded Writer
canary, while Storyboard follows its own Storyboard canary. This does not enable
those labels on the older generic analysis runner or broaden any merge authority.
Avatar executor readiness is separate from model-provider readiness. The
default unprobed state is truthful; `avatar-executor status --probe` or
authenticated `GET /v1/avatar-executor?probe=true` performs the explicit Hermes
profile check. Registry resolution and a stored binding alone remain
insufficient.
Inference calls use a bounded 120-second default suitable for local models.
All-Card answer batches and Card-guided Storyboard generation use separate
bounded 300-second and 240-second defaults because their closed results are
substantially larger. Operators may set
`HAPA_WISDOM_STUDIO_PROVIDER_TIMEOUT_SECONDS`,
`HAPA_WISDOM_STUDIO_CARD_ANSWER_TIMEOUT_SECONDS`, and
`HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS` independently. The general and
Card-answer timeouts accept 1 through 300 seconds, and the storyboard-specific
timeout accepts 1 through 420 seconds.
The longer storyboard ceiling remains bounded while accommodating structured
novel-writing responses from slower local models. A successful provider/model
canary remains current for two hours
so one atomic all-160-Card coverage run can finish; every invocation within
that window still rechecks runtime/model versions and all sealed contract
digests.

Inspect the same readiness document through any interface:

```bash
python3 -m hapa_wisdom_studio status
python3 -m hapa_wisdom_studio readiness
python3 -m hapa_wisdom_studio capabilities
python3 -m hapa_wisdom_studio provider-contract
python3 -m hapa_wisdom_studio providers list
python3 -m hapa_wisdom_studio providers probe ollama-local --depth compatibility
```

Authenticated HTTP clients can use `GET /v1/readiness`; `GET /health` and
`GET /capabilities` also embed the readiness document and the effective bounded
runtime settings. Requests for unavailable
run modes fail before durable run or Experience records are written. The API
returns HTTP `409` with `code: "mode_unavailable"`; the CLI emits a JSON error
and exits nonzero.

## Quick start

```bash
cd /path/to/hapa-wisdom-studio

# Import the source Wisdom catalog into the local runtime database.
python3 -m hapa_wisdom_studio import-cards \
  ~/Desktop/boba-tea-strum-set/hapa_card_catalog.csv

# Verify the full local workflow.
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-smoke.sqlite3 smoke

# Start the local app.
python3 -m hapa_wisdom_studio serve
```

`smoke` returns `hapa.wisdom-smoke-receipt.v1`: a machine-readable `ok`,
stable `run_id`, eight `steps_results` with durations and errors, task/artifact
summaries, and explicit zero-provider/zero-Avatar authority provenance. A
failed step returns exit code 1 with the same envelope. The legacy `checks` and
`catalogImport` detail remain present for compatible consumers.

For a restart-safe local desktop installation, build one verified artifact and
explicitly approve its current unsigned-local state:

```bash
hapa-wisdom-desktop build dist
hapa-wisdom-desktop verify-package \
  dist/hapa-wisdom-studio-*.hwsbundle --allow-unsigned-local
hapa-wisdom-desktop install \
  dist/hapa-wisdom-studio-*.hwsbundle --allow-unsigned-local
```

The installed double-click control is
`~/Applications/Hapa Wisdom Studio.command`; it offers Open, Start, Stop,
Restart, Status, Reload, Repair, and Roll Back. The user LaunchAgent serves the
web bundle sealed into the same release, pins the Storyboard timeout at 300
seconds, preserves all data outside immutable code releases, and never places
the bearer token in the renderer, process arguments, LaunchAgent environment,
status, or logs. See [Desktop package and service lifecycle](docs/DESKTOP_LIFECYCLE.md).

Open `http://127.0.0.1:8800/`. The browser receives a signed, HttpOnly,
SameSite session plus a session-bound CSRF cookie; same-origin browser writes
send the CSRF value in `X-Hapa-CSRF`. API and CLI clients use a bearer token
from `~/.hapa-wisdom-studio/node.token` or `HAPA_WISDOM_STUDIO_TOKEN` and are
CSRF-independent. Credentials are rejected in URLs.

Loopback HTTP is the safe default. A non-loopback `--host` fails closed unless
all of `HAPA_WISDOM_STUDIO_ALLOW_NON_LOOPBACK=1`, a strong Studio token, one
exact HTTPS `HAPA_WISDOM_STUDIO_PUBLIC_ORIGIN` on the bound port, and readable
`HAPA_WISDOM_STUDIO_TLS_CERT_FILE` / `HAPA_WISDOM_STUDIO_TLS_KEY_FILE` values
are present. The server then terminates TLS itself and marks both browser
cookies `Secure`. Requests also have per-IP/route-class limits, bounded body
sizes, absolute header/body read deadlines, strict Host/origin checks, and
uniform no-store/CSP/referrer/frame/content-type security headers. See
`docs/SECURITY_AND_PUBLICATION.md` for the complete boundary.

The optional Agent Registry reader defaults to `http://127.0.0.1:8737`. Prefer
an operator-controlled local token file rather than placing a credential in a
command or URL:

```bash
export HAPA_WISDOM_STUDIO_AGENT_REGISTRY_URL=http://127.0.0.1:8737
export HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE="$HOME/.hapa/agent-registry.token"
export HAPA_WISDOM_STUDIO_HERMES_TOKEN_FILE="$HOME/.hapa/hermes-api-server.token"
```

The token file contains only the bearer token and should be readable only by
the local operator. `HAPA_AGENT_REGISTRY_TOKEN` or
`HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN` may supply the same credential from
the process environment. Set `HAPA_WISDOM_STUDIO_AGENT_REGISTRY_ENABLED=0` for
an intentional disabled state. Origins containing credentials, paths, query
strings, fragments, redirects, or non-loopback hosts are rejected, and no
credential value or token-file path appears in public status or errors.
The Hermes token may instead be supplied in
`HAPA_WISDOM_STUDIO_HERMES_TOKEN`. Its endpoint is selected per explicit
binding and is likewise restricted to a credential-free HTTP loopback origin.

## CLI examples

```bash
python3 -m hapa_wisdom_studio health
python3 -m hapa_wisdom_studio status
python3 -m hapa_wisdom_studio readiness
python3 -m hapa_wisdom_studio capabilities
python3 -m hapa_wisdom_studio providers list
python3 -m hapa_wisdom_studio providers probe omlx-local --depth compatibility
python3 -m hapa_wisdom_studio providers select omlx-local qwen38-flash-next
python3 -m hapa_wisdom_studio agent-registry status
python3 -m hapa_wisdom_studio agent-registry list
python3 -m hapa_wisdom_studio agent-registry resolve agent-... \
  --role continuity-sentinel --capability capability-id-from-registry
python3 -m hapa_wisdom_studio source-registry document
python3 -m hapa_wisdom_studio source-registry entry S1
python3 -m hapa_wisdom_studio source-registry citation <opaque-locator-id>
python3 -m hapa_wisdom_studio source-registry replay
python3 -m hapa_wisdom_studio tag-registry document
python3 -m hapa_wisdom_studio tag-registry resolve "point of view"
python3 -m hapa_wisdom_studio tag-registry search --category wtagcat-narrative \
  --family wtagfam-voice --query voice
python3 -m hapa_wisdom_studio tag-registry tag wtag-voice
python3 -m hapa_wisdom_studio tag-registry card NAR-001
python3 -m hapa_wisdom_studio tag-registry audit
python3 -m hapa_wisdom_studio learning-taxonomy document
python3 -m hapa_wisdom_studio learning-taxonomy track wlearntrack-01-narrative-craft
python3 -m hapa_wisdom_studio learning-taxonomy family wlearnfam-04-perspective-consciousness-voice
python3 -m hapa_wisdom_studio learning-taxonomy facet wlearnfacet-voice-perspective
python3 -m hapa_wisdom_studio learning-taxonomy subdeck "Point of view"
python3 -m hapa_wisdom_studio learning-taxonomy card NAR-001
python3 -m hapa_wisdom_studio learning-taxonomy replay
python3 -m hapa_wisdom_studio semantic-quality reference
python3 -m hapa_wisdom_studio semantic-quality evaluate semantic-suite.json \
  --thresholds semantic-thresholds.json
python3 -m hapa_wisdom_studio semantic-quality replay semantic-report.json
python3 -m hapa_wisdom_studio experience tail <project-id> NAR-001
python3 -m hapa_wisdom_studio experience list <project-id> NAR-001
python3 -m hapa_wisdom_studio experience append <project-id> NAR-001 experience-request.json
python3 -m hapa_wisdom_studio experience correct <project-id> NAR-001 \
  <experience-event-id> correction-request.json
python3 -m hapa_wisdom_studio experience checkpoint <project-id> NAR-001
python3 -m hapa_wisdom_studio experience replay <project-id> NAR-001 --cursor cursor.json
python3 -m hapa_wisdom_studio evidence-anchor create <project-id> anchor.json
python3 -m hapa_wisdom_studio evidence-anchor current <project-id> <anchor-id>
python3 -m hapa_wisdom_studio evidence-anchor rebase-propose \
  <project-id> <anchor-id> rebase.json
python3 -m hapa_wisdom_studio evidence-anchor review-append \
  <project-id> <anchor-id> <rebase-id> review.json
python3 -m hapa_wisdom_studio evidence-anchor recover <project-id>
python3 -m hapa_wisdom_studio avatar-executor status --probe
python3 -m hapa_wisdom_studio avatar-executor bindings
python3 -m hapa_wisdom_studio avatar-executor bind agent-... \
  --role continuity-sentinel --profile wisdom-continuity --model model-id \
  --capability capability-id-from-registry \
  --provider-version 0.17.0 --model-version model-artifact-version \
  --profile-attestation hardened-hermes-attestation.json
python3 -m hapa_wisdom_studio avatar-executor start avatar-request.json \
  --timeout 180 --fallback-policy none
python3 -m hapa_wisdom_studio avatar-executor refresh <job-id>
python3 -m hapa_wisdom_studio avatar-executor events <job-id>
python3 -m hapa_wisdom_studio avatar-executor approve <job-id> once
python3 -m hapa_wisdom_studio avatar-executor cancel <job-id>
python3 -m hapa_wisdom_studio avatar-executor replay <job-id>
python3 -m hapa_wisdom_studio route-preview --project <project-id> \
  --writing "The bounded passage to route" --context "Known constraints" \
  --execution-path verified-provider --verify-provider
python3 -m hapa_wisdom_studio run --project <project-id> --mode evaluate \
  --execution-path verified-provider --verify-provider --cards NAR-009
python3 -m hapa_wisdom_studio mode run <project-id> evaluate \
  evaluate-opening-scene-v1 mode-evaluate-input.json
python3 -m hapa_wisdom_studio mode list <project-id> --mode evaluate
python3 -m hapa_wisdom_studio mode show <project-id> <mode-run-id>
python3 -m hapa_wisdom_studio mode replay <project-id> <mode-run-id>
python3 -m hapa_wisdom_studio mode recover <project-id>
python3 -m hapa_wisdom_studio tool-authority policy
python3 -m hapa_wisdom_studio tool-authority list <project-id> --decision deny
python3 -m hapa_wisdom_studio tool-authority show <project-id> <record-id>
python3 -m hapa_wisdom_studio tool-authority replay <project-id> <record-id>
python3 -m hapa_wisdom_studio tool-authority recover <project-id>
python3 -m hapa_wisdom_studio semantic-migration template <project-id>
python3 -m hapa_wisdom_studio semantic-migration projection <project-id>
python3 -m hapa_wisdom_studio semantic-migration apply <project-id> migration.json
python3 -m hapa_wisdom_studio semantic-migration show <project-id> <migration-id>
python3 -m hapa_wisdom_studio semantic-migration rollback \
  <project-id> <migration-id> rollback.json
python3 -m hapa_wisdom_studio semantic-migration replay <project-id> <migration-id>
python3 -m hapa_wisdom_studio semantic-migration recover <project-id>
python3 -m hapa_wisdom_studio cards --deck Narrative --query causality
python3 -m hapa_wisdom_studio card-relationships --relation requires
python3 -m hapa_wisdom_studio card-dependency-gate REV-007
python3 -m hapa_wisdom_studio activation-bundles
python3 -m hapa_wisdom_studio activation-bundles --retrieve scene-chapter-review
python3 -m hapa_wisdom_studio project create "My Novel"
python3 -m hapa_wisdom_studio ingest <project-id> ~/Documents/novel.md
python3 -m hapa_wisdom_studio ingest <project-id> ~/Documents/novel.docx
python3 -m hapa_wisdom_studio distill <project-id>
python3 -m hapa_wisdom_studio semantic-distill-plan <project-id> --unit-type scene
python3 -m hapa_wisdom_studio semantic-distill-run <project-id> \
  --unit <hierarchy-unit-id> --verify-provider
python3 -m hapa_wisdom_studio semantic-distill-incremental-plan <project-id> \
  --unit-type scene
python3 -m hapa_wisdom_studio semantic-distill-incremental-run <project-id> \
  --unit-type scene --verify-provider
python3 -m hapa_wisdom_studio semantic-distill-incremental-show <run-id>
python3 -m hapa_wisdom_studio semantic-distill-incremental-replay <run-id>
python3 -m hapa_wisdom_studio semantic-distill-incremental-recover <project-id>
python3 scripts/run_novel_benchmark.py --all \
  --output-dir benchmarks/novel-scale/latest --enforce-budgets
python3 -m hapa_wisdom_studio semantic-candidates <project-id> \
  --review-status pending-human-review --history
python3 -m hapa_wisdom_studio semantic-candidate-review <project-id> \
  <candidate-revision-id> confirm-candidate \
  --rationale "The sealed quotation directly supports this candidate"
python3 -m hapa_wisdom_studio semantic-distillation-replay <batch-id>
python3 -m hapa_wisdom_studio semantic-distillation-recover <project-id>
python3 -m hapa_wisdom_studio semantic-review queue <project-id> \
  --candidate-class relationship --review-status pending-human-review
python3 -m hapa_wisdom_studio semantic-review append <project-id> semantic-review-command.json
python3 -m hapa_wisdom_studio semantic-review replay <project-id> <review-id>
python3 -m hapa_wisdom_studio semantic-review recover <project-id>
python3 -m hapa_wisdom_studio card-answer-plan <project-id> \
  --unit <hierarchy-unit-id> --cards-per-request 20 --verify-provider
python3 -m hapa_wisdom_studio card-answer-run <project-id> \
  --unit <hierarchy-unit-id> --cards-per-request 20 --verify-provider
python3 -m hapa_wisdom_studio card-answer-coverage <project-id> \
  --view exploration-priority --tag wtag-affect
python3 -m hapa_wisdom_studio storyboard-generation-inputs <project-id>
python3 -m hapa_wisdom_studio storyboard-generate <project-id> draft-one \
  --source-unit <hierarchy-unit-id> \
  --semantic-candidate <candidate-revision-id> \
  --card-run <card-protocol-run-id> --verify-provider
python3 -m hapa_wisdom_studio blind-evaluation profile-create \
  <project-id> reader-profile-request.json
python3 -m hapa_wisdom_studio blind-evaluation session-create \
  <project-id> blind-session-request.json
python3 -m hapa_wisdom_studio blind-evaluation packet \
  <project-id> <session-id>
python3 -m hapa_wisdom_studio blind-evaluation result-submit \
  <project-id> <session-id> primary-result.json
python3 -m hapa_wisdom_studio blind-evaluation seal \
  <project-id> <session-id> blind-seal.json
python3 -m hapa_wisdom_studio blind-evaluation replay \
  <project-id> <session-id>
python3 -m hapa_wisdom_studio revision-pass status <project-id>
python3 -m hapa_wisdom_studio revision-pass start <project-id>
python3 -m hapa_wisdom_studio revision-pass evaluate <project-id> revision-pass-evaluation.json
python3 -m hapa_wisdom_studio revision-pass transition <project-id> scene-design \
  --expected-transition <transition-id> --reason "Architecture and sequence are settled"
python3 -m hapa_wisdom_studio revision-pass history <project-id>
python3 -m hapa_wisdom_studio revision-pass replay <project-id> <evaluation-id>
python3 -m hapa_wisdom_studio revision-pass recover <project-id>
python3 -m hapa_wisdom_studio opportunity status <project-id>
python3 -m hapa_wisdom_studio opportunity show <project-id> <ticket-id>
python3 -m hapa_wisdom_studio opportunity transition <project-id> <ticket-id> eligible \
  --reason "Exact source evidence and required dependencies are present"
python3 -m hapa_wisdom_studio opportunity recover <project-id>
python3 -m hapa_wisdom_studio patch-preview template <project-id> <diff-id>
python3 -m hapa_wisdom_studio patch-preview create <project-id> patch-preview-create.json
python3 -m hapa_wisdom_studio patch-preview list <project-id>
python3 -m hapa_wisdom_studio patch-preview show <project-id> <proposal-id>
python3 -m hapa_wisdom_studio patch-preview revise \
  <project-id> <proposal-id> patch-preview-revision.json
python3 -m hapa_wisdom_studio patch-preview replay <project-id> <proposal-id>
python3 -m hapa_wisdom_studio partial-merge template <project-id> <patch-preview-id>
python3 -m hapa_wisdom_studio partial-merge create <project-id> partial-merge-create.json
python3 -m hapa_wisdom_studio partial-merge list <project-id>
python3 -m hapa_wisdom_studio partial-merge show <project-id> <partial-merge-id> \
  --revision <selection-revision-id>
python3 -m hapa_wisdom_studio partial-merge revise \
  <project-id> <partial-merge-id> partial-merge-revision.json
python3 -m hapa_wisdom_studio partial-merge replay <project-id> <partial-merge-id>
python3 -m hapa_wisdom_studio partial-merge recover <project-id>
python3 -m hapa_wisdom_studio partial-merge accept \
  <project-id> <partial-merge-id> partial-merge-acceptance.json
python3 -m hapa_wisdom_studio partial-merge acceptance-show \
  <project-id> <acceptance-id>
python3 -m hapa_wisdom_studio partial-merge acceptance-replay \
  <project-id> <acceptance-id>
python3 -m hapa_wisdom_studio partial-merge acceptance-recover <project-id>
python3 -m hapa_wisdom_studio partial-merge acceptance-sentinel-template \
  <project-id> <acceptance-id>
python3 -m hapa_wisdom_studio partial-merge acceptance-sentinel-append \
  <project-id> <acceptance-id> derived-sentinel-command.json
python3 -m hapa_wisdom_studio partial-merge acceptance-sentinel-replay \
  <project-id> <acceptance-id>
python3 -m hapa_wisdom_studio partial-merge acceptance-orphans <project-id>
python3 -m hapa_wisdom_studio partial-merge acceptance-orphan-dispose \
  <project-id> orphan-disposition.json
python3 -m hapa_wisdom_studio writer-generation template <project-id> \
  <revision-transaction-id> <accepted-proposal-id> <patch-preview-id> <patch-preview-revision-id>
python3 -m hapa_wisdom_studio writer-generation generate \
  <project-id> writer-generation-command.json --verify-provider
python3 -m hapa_wisdom_studio writer-generation list <project-id>
python3 -m hapa_wisdom_studio writer-generation show <project-id> <generation-id>
python3 -m hapa_wisdom_studio writer-generation replay <project-id> <generation-id>
python3 -m hapa_wisdom_studio writer-generation recover <project-id>
python3 -m hapa_wisdom_studio rewrite-variant template <project-id>
python3 -m hapa_wisdom_studio rewrite-variant capture \
  <project-id> rewrite-variant-create.json
python3 -m hapa_wisdom_studio rewrite-variant list <project-id>
python3 -m hapa_wisdom_studio rewrite-variant show \
  <project-id> <rewrite-variant-id> --revision <revision-id>
python3 -m hapa_wisdom_studio rewrite-variant review \
  <project-id> <rewrite-variant-id> --revision <revision-id>
python3 -m hapa_wisdom_studio rewrite-variant revise \
  <project-id> <rewrite-variant-id> rewrite-variant-revision.json
python3 -m hapa_wisdom_studio rewrite-variant replay \
  <project-id> <rewrite-variant-id>
python3 -m hapa_wisdom_studio rewrite-variant recover <project-id>
python3 -m hapa_wisdom_studio continuity-sentinel template \
  <project-id> <writer-variant-id>
python3 -m hapa_wisdom_studio continuity-sentinel append \
  <project-id> continuity-sentinel-command.json
python3 -m hapa_wisdom_studio continuity-sentinel list <project-id>
python3 -m hapa_wisdom_studio continuity-sentinel show \
  <project-id> <sentinel-id> --revision <revision-id>
python3 -m hapa_wisdom_studio continuity-sentinel replay <project-id> <sentinel-id>
python3 -m hapa_wisdom_studio continuity-sentinel recover <project-id>
python3 -m hapa_wisdom_studio ai-job submit <project-id> semantic-distillation \
  '{"unitType":"scene"}' --idempotency-key distill-current-scenes
python3 -m hapa_wisdom_studio ai-job list <project-id>
python3 -m hapa_wisdom_studio ai-job show <project-id> <job-id> --events
python3 -m hapa_wisdom_studio ai-job wait <project-id> <job-id> --timeout 30
python3 -m hapa_wisdom_studio ai-job cancel <project-id> <job-id> \
  --reason "Pause this pass"
python3 -m hapa_wisdom_studio ai-job resume <project-id> <job-id> \
  --reason "Continue from exact checkpoints"
python3 -m hapa_wisdom_studio ai-job replay <project-id> <job-id>
python3 -m hapa_wisdom_studio ai-job recover <project-id>
python3 -m hapa_wisdom_studio content-artifact put-snapshot <project-id> \
  --file manuscript.md --reference-id accepted-head-snapshot
python3 -m hapa_wisdom_studio content-artifact put-diff <project-id> \
  --file proposed.patch --reference-id rewrite-diff \
  --base-digest <sha256> --target-digest <sha256>
python3 -m hapa_wisdom_studio revision-control head <project-id>
python3 -m hapa_wisdom_studio revision-control branch-create <project-id> \
  <branch-id> <branch-key> --baseline-snapshot <reference-id> \
  --expected-head-version <version-id> --expected-head-digest <sha256>
python3 -m hapa_wisdom_studio revision-control branch-show <project-id> <branch-id>
python3 -m hapa_wisdom_studio revision-control diff-show <project-id> <diff-id>
python3 -m hapa_wisdom_studio revision-control decide <project-id> <decision-id> \
  branch-diff <diff-id> accept --expected-head-version <version-id> \
  --expected-head-digest <sha256> --rationale "Accept this bounded patch"
python3 -m hapa_wisdom_studio revision-control history <project-id>
python3 -m hapa_wisdom_studio revision-control recover <project-id>
python3 -m hapa_wisdom_studio story-objects <project-id> --type character
python3 -m hapa_wisdom_studio story-artifact-create <project-id> storyboard main \
  --payload storyboard.json --decision-state proposed
python3 -m hapa_wisdom_studio story-artifact-list <project-id> --type storyboard
python3 -m hapa_wisdom_studio story-artifact-show <project-id> \
  <artifact-id> --history
python3 -m hapa_wisdom_studio story-artifact-revise <project-id> \
  <artifact-id> <expected-parent-revision-id> --payload revised-scene-card.json
python3 -m hapa_wisdom_studio story-artifact-recover <project-id>
python3 -m hapa_wisdom_studio storyboard-workbench template <project-id>
python3 -m hapa_wisdom_studio storyboard-workbench submit <project-id> workbench-command.json
python3 -m hapa_wisdom_studio storyboard-workbench list <project-id>
python3 -m hapa_wisdom_studio storyboard-workbench show <project-id> <command-id>
python3 -m hapa_wisdom_studio storyboard-workbench replay <project-id> <command-id>
python3 -m hapa_wisdom_studio storyboard-workbench recover <project-id>
python3 -m hapa_wisdom_studio causality append <project-id> causal-request.json
python3 -m hapa_wisdom_studio causality list <project-id>
python3 -m hapa_wisdom_studio causality get <project-id> <graph-id>
python3 -m hapa_wisdom_studio causality replay <project-id> <graph-id>
python3 -m hapa_wisdom_studio causality recover <project-id> <graph-id>
python3 -m hapa_wisdom_studio run --project <project-id> \
  --mode evaluate --symptom "The chapter does not start"
python3 -m hapa_wisdom_studio events
```

All CLI output is JSON.

## API shape

Public:

- `GET /health`
- `GET /` and static UI assets

HTTP manuscript ingest is content-only and closed: it accepts exactly
`{"content":"...","sourceName":"manuscript.md"}`. It never resolves a caller-
supplied server path; `sourceName` is a bounded `.txt`, `.md`, or `.markdown`
base name. The local CLI retains explicit operator-owned file import. HTTP Card
import accepts only `{"catalogId":"hapa-wisdom-card-catalog"}`, which resolves
to the exact operator-configured `HAPA_WISDOM_STUDIO_CATALOG_PATH`; arbitrary
paths, traversal, symlinks, and caller-supplied actor attribution are rejected.

Authenticated:

- `GET /capabilities`
- `GET /v1/public-docs`, `GET /v1/public-docs/{documentId}`
- `GET /v1/projects/{projectId}/characters`
- `GET /v1/projects/{projectId}/characters/{characterId}`
- `POST /v1/projects/{projectId}/characters/{characterId}/profile-revisions`
- `GET /v1/readiness`
- `GET /v1/provider-contract`
- `GET /v1/providers`, `GET /v1/providers/{id}`
- `POST /v1/providers/{id}/probe`, `POST /v1/providers/{id}/invoke`
- `PUT /v1/provider-selection`
- `GET /v1/agent-registry`
- `GET /v1/agent-registry/agents`
- `POST /v1/agent-registry/resolve`
- `GET /v1/tool-authority/policy`
- `GET /v1/projects/{projectId}/tool-authority/audit`
- `GET /v1/projects/{projectId}/tool-authority/audit/{recordId}`
- `GET /v1/projects/{projectId}/tool-authority/audit/{recordId}/replay`
- `GET /v1/projects/{projectId}/tool-authority/audit/recover`
- `GET /v1/source-registry`
- `GET /v1/source-registry/entries/{sourceId}`
- `GET /v1/source-registry/citations/{locatorId}`
- `GET /v1/source-registry/replay|audit`
- `GET /v1/tag-registry`
- `GET /v1/tag-registry/tags|categories|families|aliases|locators/{id}`
- `GET /v1/tag-registry/resolve?value=...`
- `GET /v1/tag-registry/search?q=...&categoryId=...&familyId=...`
- `GET /v1/tag-registry/cards/{cardId}`
- `GET /v1/tag-registry/replay|audit`
- `GET /v1/subdeck-taxonomy`
- `GET /v1/subdeck-taxonomy/tracks|families|facets/{id}`
- `GET /v1/subdeck-taxonomy/assignments/{urlencodedExactSubdeckLabel}`
- `GET /v1/subdeck-taxonomy/cards/{cardId}`
- `GET /v1/subdeck-taxonomy/replay`
- `GET /v1/quality/semantic-extraction/reference`
- `POST /v1/quality/semantic-extraction/evaluate`
- `POST /v1/quality/semantic-extraction/replay`
- `GET /v1/projects/{projectId}/cards/{cardId}/experience[/tail|/projection|/health]`
- `GET /v1/projects/{projectId}/cards/{cardId}/experience/events/{eventId}`
- `POST /v1/projects/{projectId}/cards/{cardId}/experience/events`
- `POST /v1/projects/{projectId}/cards/{cardId}/experience/events/{eventId}/correct|supersede`
- `POST /v1/projects/{projectId}/cards/{cardId}/experience/checkpoints|replay|recover`
- `POST /v1/projects/{projectId}/evidence-anchors`
- `GET /v1/projects/{projectId}/evidence-anchors/{anchorId}[/current|/replay]`
- `POST /v1/projects/{projectId}/evidence-anchors/{anchorId}/rebases`
- `GET /v1/projects/{projectId}/evidence-anchors/{anchorId}/rebases/{rebaseId}[/replay]`
- `POST /v1/projects/{projectId}/evidence-anchors/{anchorId}/rebases/{rebaseId}/reviews`
- `GET /v1/projects/{projectId}/evidence-anchors/{anchorId}/rebases/{rebaseId}/reviews/{reviewId}[/replay]`
- `GET /v1/projects/{projectId}/evidence-anchors/recover`
- `GET /v1/avatar-executor`, `GET|POST /v1/avatar-executor/bindings`
- `POST /v1/avatar-executor/jobs`
- `GET /v1/avatar-executor/jobs/{id}`
- `GET /v1/avatar-executor/jobs/{id}/events` (JSON or SSE)
- `GET /v1/avatar-executor/jobs/{id}/replay`
- `POST /v1/avatar-executor/jobs/{id}/sync-events|refresh|approval|cancel`
- `GET /v1/cards`, `/v1/cards/{id}`, `/v1/decks`
- `POST /v1/cards/import`
- `GET /v1/card-relationships`
- `GET /v1/card-dependency-gate`
- `GET /v1/activation-bundles`, `POST /v1/activation-bundles/retrieve`
- `POST /v1/card-routes/preview`
- `GET|POST /v1/projects`
- `POST /v1/projects/{id}/ingest|distill|constitution`
- `GET /v1/projects/{id}/workspace|manuscript|story-objects|answers`
- `GET /v1/projects/{id}/semantic-distillation-plan`
- `POST /v1/projects/{id}/semantic-distillations`
- `GET /v1/projects/{id}/semantic-candidates`
- `GET /v1/projects/{id}/heuristic-semantic-migration-template`
- `GET /v1/projects/{id}/heuristic-semantic-projection`
- `GET|POST /v1/projects/{id}/heuristic-semantic-migrations`
- `GET /v1/projects/{id}/heuristic-semantic-migrations/{migrationId}`
- `POST /v1/projects/{id}/heuristic-semantic-migrations/{migrationId}/rollback`
- `GET /v1/projects/{id}/heuristic-semantic-migrations/{migrationId}/replay`
- `GET /v1/projects/{id}/heuristic-semantic-migrations/recover`
- `GET /v1/projects/{id}/semantic-candidates/{revisionId}`
- `POST /v1/projects/{id}/semantic-candidates/{revisionId}/review`
- `GET /v1/projects/{id}/semantic-distillation-batches/{batchId}`
- `POST /v1/projects/{id}/semantic-distillation-batches/{batchId}/replay`
- `POST /v1/projects/{id}/semantic-distillations/recover`
- `GET|POST /v1/projects/{id}/semantic-review`
- `GET /v1/projects/{id}/semantic-review/{reviewId}/replay`
- `GET /v1/projects/{id}/semantic-review/recover`
- `GET /v1/projects/{id}/semantic-distillation-incremental-plan`
- `POST /v1/projects/{id}/semantic-distillation-incremental-runs`
- `GET /v1/projects/{id}/semantic-distillation-incremental-runs/{runId}`
- `POST /v1/projects/{id}/semantic-distillation-incremental-runs/{runId}/replay`
- `POST /v1/projects/{id}/semantic-distillation-incremental-runs/recover`
- `GET|POST /v1/projects/{id}/causality-graphs`
- `GET /v1/projects/{id}/causality-graphs/{graphId}`
- `GET /v1/projects/{id}/causality-graphs/{graphId}/replay`
- `GET /v1/projects/{id}/temporal-models`
- `GET /v1/projects/{id}/temporal-models/{modelId}`
- `GET /v1/projects/{id}/temporal-models/{modelId}/history`
- `GET /v1/projects/{id}/temporal-models/{modelId}/tickets`
- `GET /v1/projects/{id}/temporal-models/{modelId}/replay`
- `GET /v1/projects/{id}/narrative-threads`
- `GET /v1/projects/{id}/narrative-threads/history`
- `GET /v1/projects/{id}/narrative-threads/replay`
- `GET|POST /v1/projects/{id}/reader-profiles`
- `GET /v1/projects/{id}/reader-profiles/{profileId}`
- `POST /v1/projects/{id}/reader-profiles/{profileId}/revisions`
- `GET|POST /v1/projects/{id}/blind-evaluations`
- `GET /v1/projects/{id}/blind-evaluations/{sessionId}[/packet]`
- `POST /v1/projects/{id}/blind-evaluations/{sessionId}/results|seal|replay`
- `POST /v1/projects/{id}/card-answer-plan`
- `GET|POST /v1/projects/{id}/card-answers`
- `GET /v1/projects/{id}/storyboard-generation-inputs`
- `POST /v1/projects/{id}/storyboard-generations`
- `GET|POST /v1/projects/{id}/story-artifacts`
- `GET /v1/projects/{id}/story-artifacts/{artifactId}`
- `POST /v1/projects/{id}/story-artifacts/{artifactId}/revisions`
- `POST /v1/projects/{id}/story-artifacts/recover`
- `GET /v1/projects/{id}/reverse-outline`
- `GET|POST /v1/projects/{id}/reverse-outline/plans`
- `GET /v1/projects/{id}/reverse-outline/plans/{planId}`
- `POST /v1/projects/{id}/reverse-outline/plans/{planId}/events`
- `GET /v1/projects/{id}/reverse-outline/plans/{planId}/replay`
- `GET /v1/projects/{id}/revision-passes`
- `GET /v1/projects/{id}/revision-passes/targets|history`
- `POST /v1/projects/{id}/revision-passes/start|transition|evaluations|recover`
- `POST /v1/projects/{id}/revision-passes/evaluations/{evaluationId}/replay`
- `GET /v1/projects/{id}/opportunities`
- `GET /v1/projects/{id}/opportunities/{ticketId}|recover`
- `POST /v1/projects/{id}/opportunities/{ticketId}/transitions`
- `GET /v1/projects/{id}/content-artifacts`
- `POST /v1/projects/{id}/content-artifacts/snapshots|diffs`
- `GET /v1/projects/{id}/content-artifacts/{referenceId}[/content|/replay]`
- `GET /v1/projects/{id}/content-artifacts/verify`
- `POST /v1/projects/{id}/content-artifacts/{referenceId}/export`
- `POST /v1/projects/{id}/content-artifacts/bundles/export|restore`
- `GET /v1/projects/{id}/revision-head|revision-head/history`
- `GET /v1/projects/{id}/revision-head/decisions/{decisionId}`
- `POST /v1/projects/{id}/revision-head/decisions`
- `GET|POST /v1/projects/{id}/revision-branches`
- `GET /v1/projects/{id}/revision-branches/{branchId}`
- `POST /v1/projects/{id}/revision-branches/{branchId}/diffs`
- `GET /v1/projects/{id}/revision-diffs/{diffId}[/replay]`
- `GET /v1/projects/{id}/revision-diffs/{diffId}/patch-preview-template`
- `GET|POST /v1/projects/{id}/patch-previews`
- `GET /v1/projects/{id}/patch-previews/{proposalId}`
- `POST /v1/projects/{id}/patch-previews/{proposalId}/revisions`
- `GET /v1/projects/{id}/patch-previews/{proposalId}/replay`
- `GET /v1/projects/{id}/patch-previews/{proposalId}/partial-merge-template`
- `GET|POST /v1/projects/{id}/partial-merges`
- `GET /v1/projects/{id}/partial-merges/{partialMergeId}[?revision=REVISION_ID]`
- `POST /v1/projects/{id}/partial-merges/{partialMergeId}/revisions`
- `GET /v1/projects/{id}/partial-merges/{partialMergeId}/replay`
- `GET /v1/projects/{id}/partial-merges/recovery`
- `POST /v1/projects/{id}/partial-merges/{partialMergeId}/acceptances`
- `GET /v1/projects/{id}/partial-merge-acceptances/{acceptanceId}`
- `GET /v1/projects/{id}/partial-merge-acceptances/{acceptanceId}/replay`
- `GET /v1/projects/{id}/partial-merge-acceptances/recovery`
- `GET /v1/projects/{id}/partial-merge-acceptances/{acceptanceId}/derived-sentinel-template`
- `POST /v1/projects/{id}/partial-merge-acceptances/{acceptanceId}/derived-sentinels`
- `GET /v1/projects/{id}/partial-merge-acceptances/{acceptanceId}/derived-sentinel-replay`
- `GET /v1/projects/{id}/partial-merge-acceptances/orphans`
- `POST /v1/projects/{id}/partial-merge-acceptances/orphans/dispositions`

Partial-derived accepted-head writes require a Database-owned, default-deny,
thread-local exact permit opened only by the acceptance adapter around its
sealed decision. The first acceptance call only materializes the exact subset;
a separately appended Continuity Sentinel revision must reassess that exact
derived candidate and pass while current before an exact retry may execute the
human decision. Pre-record crash artifacts remain inert and are discoverable;
human `preserve-inert` disposition appends custody without deletion or adoption.
This protects normal Studio service and SQLite connections;
it does not claim resistance to a hostile database/filesystem owner or trusted
in-process code that can replace functions, drop triggers, or rewrite files.
Replay remains fail-closed for malformed or drifted records.
- `GET /v1/projects/{id}/writer-generation-template?revisionTransactionId=...&acceptedProposalId=...&patchPreviewProposalId=...&patchPreviewRevisionId=...`
- `GET|POST /v1/projects/{id}/writer-generations`
- `GET /v1/projects/{id}/writer-generations/{generationId}`
- `GET /v1/projects/{id}/writer-generations/{generationId}/replay`
- `GET /v1/projects/{id}/writer-generations/recover`
- `GET /v1/projects/{id}/rewrite-variant-template`
- `GET|POST /v1/projects/{id}/rewrite-variants`
- `GET /v1/projects/{id}/rewrite-variants/{rewriteVariantId}`
- `POST /v1/projects/{id}/rewrite-variants/{rewriteVariantId}/revisions`
- `GET /v1/projects/{id}/rewrite-variants/{rewriteVariantId}/revisions/{revisionId}`
- `GET /v1/projects/{id}/rewrite-variants/{rewriteVariantId}/replay`
- `GET /v1/projects/{id}/rewrite-variants/recover`
- `GET /v1/projects/{id}/continuity-sentinel-template?writerVariantId=...`
- `GET|POST /v1/projects/{id}/continuity-sentinels`
- `GET /v1/projects/{id}/continuity-sentinels/{sentinelId}[?revisionId=REVISION_ID]`
- `GET /v1/projects/{id}/continuity-sentinels/{sentinelId}/replay`
- `GET /v1/projects/{id}/continuity-sentinels/recover`
- `GET|POST /v1/projects/{id}/ai-jobs`
- `GET /v1/projects/{id}/ai-jobs/{jobId}[?events=true]`
- `GET /v1/projects/{id}/ai-jobs/{jobId}/wait|replay`
- `POST /v1/projects/{id}/ai-jobs/{jobId}/cancel|resume`
- `POST /v1/projects/{id}/ai-jobs/recover`
- `GET|POST /v1/projects/{id}/mode-runs`
- `GET /v1/projects/{id}/mode-runs/{runId}`
- `GET /v1/projects/{id}/mode-runs/{runId}/replay`
- `GET /v1/projects/{id}/mode-runs/recover`
- `POST /v1/projects/{id}/revision-rollbacks`
- `GET /v1/projects/{id}/revision-rollbacks/{rollbackId}`
- `GET /v1/projects/{id}/revision-control/recover|verify`
- `POST /v1/runs`, `GET /v1/runs/{id}`
- `POST /v1/story-objects/{id}/revise`
- `POST /v1/proposals/{id}/decision`
- `GET /v1/events`

See `docs/API_CLI_UI.md` for requests and response contracts.

Long semantic, all-Card, Card-council, Storyboard, and bounded rewrite work can
run through the durable job plane. It records exact affected units, immutable
attempts, cooperative cancellation, and per-unit checkpoints. A retry skips
successful units. Job completion is coordination evidence only: it does not by
itself accept prose, move the manuscript head, promote canon, append Card
Experience, or prove Avatar participation. See
`docs/AI_JOB_ORCHESTRATOR.md` for the state and commit-boundary contract.

The Mode Orchestrator is the authority router above those domain workflows. It
does not turn a label into hidden permission: each mode has a different closed
input, output disposition, and negative contract. Receipts bind the command,
result reference, authenticated actor, exact mode authority, and body-free
lineage event. Exact idempotent retries never redispatch work; replay and
recovery audit without rewriting history. Its independent contract readiness is
reported at `operations.modeOrchestration.contracts`. See
`docs/MODE_ORCHESTRATOR.md`.

## Hapa ownership

- **This app:** authoring custody for Wisdom Cards, projects, story objects,
  manuscript versions, cases, proposals, and Experience.
- **Hapa Anvil:** optional standards evaluation/forge consumer.
- **Hapa Overwind:** the released Card Plane is the acknowledged subscriber
  truth for published Card events, but this Studio's publication adapter is
  still planned. Its Elasticsearch/Redis layers remain rebuildable projections.
- **Hapa Agent Registry:** implemented optional source of stable public actor
  identity, Avatar status, and capability advertisements. Resolution is
  discovery-only and records eligibility, never execution or mutation
  authority.
- **Hermes:** implemented optional bounded executor adapter. It owns neither
  Registry identity nor manuscript authority; the Studio owns the explicit
  profile binding, proposal-only policy, execution ledger, and output seal.
- **Ollama / Hapa LLaDA:** local inference transports. They can be probed now;
  a probe is not an Avatar identity or permission to change manuscript state.
- **Hapa Lore:** optional approved lesson/canon promotion.
- **Hapa Overwatch / Quest Keeper:** append-only implementation board
  `hapa-app-hapa-wisdom-studio`.

## Documentation

- [Authenticated allowlisted in-app public documentation](docs/IN_APP_DOCUMENTATION.md)
- [Local DOCX, EPUB, Fountain, FDX, and Scrivener adapters](docs/FORMAT_ADAPTERS.md)
- [Applicable stack parity and non-applicable Unity boundary](docs/STACK_PARITY.md)
- [Deterministic structured smoke receipt](docs/SMOKE_RECEIPT.md)
- [Product design](docs/PRODUCT_DESIGN.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Card and narrative schema](docs/CARD_AND_NARRATIVE_SCHEMA.md)
- [Source-synchronized reverse outline](docs/REVERSE_OUTLINE.md)
- [Durable Storyboard Workbench proposals](docs/STORYBOARD_WORKBENCH.md)
- [Exact patch impact preview](docs/PATCH_PREVIEW.md)
- [Human partial merge selections](docs/PARTIAL_MERGE.md)
- [Bounded Writer generation](docs/WRITER_GENERATION.md)
- [Editable Rewrite Variant store](docs/REWRITE_VARIANT_STORE.md)
- [Post-generation Continuity Sentinel](docs/CONTINUITY_SENTINEL.md)
- [Six-contract Mode Orchestrator](docs/MODE_ORCHESTRATOR.md)
- [Closed Tool Authority and body-free audit](docs/TOOL_AUTHORITY.md)
- [Append-only heuristic-to-semantic migration](docs/HEURISTIC_SEMANTIC_MIGRATION.md)
- [Desktop package and service lifecycle](docs/DESKTOP_LIFECYCLE.md)
- [Card lifecycle governance](docs/CARD_GOVERNANCE.md)
- [Source review](docs/SOURCE_REVIEW.md)
- [UI/API/CLI contract](docs/API_CLI_UI.md)
- [Memory operations API/CLI and portable export](docs/MEMORY_OPERATIONS_API_CLI_2026-09-20.md)
- [Memory Experience chronology and semantic zoom](docs/MEMORY_EXPERIENCE_BROWSER_2026-09-20.md)
- [Novel-scale benchmark contract and pinned evidence](docs/NOVEL_SCALE_BENCHMARK.md)
- [Security and publication boundary](docs/SECURITY_AND_PUBLICATION.md)

## Verification

The public synthetic golden set in `tests/fixtures/golden_narratives` supplies
the same source-oracle pairs to Python, API, CLI, and browser tests. It includes
a short scene, a multi-chapter case, and a deterministic 66,663-word novel-scale
corpus with exact anchors, identities, relationships, causality, chronology,
Card evidence/ambiguity, storyboard beats, protected voice, and bounded rewrite
expectations. No private manuscript text is included.

```bash
python3 -m unittest discover -s tests -v
python3 -m unittest -v tests.test_desktop_package tests.test_desktop_lifecycle tests.test_desktop_cli
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-smoke.sqlite3 smoke
python3 -m json.tool hapa-node.json >/dev/null
for schema in schemas/*.json; do python3 -m json.tool "$schema" >/dev/null; done
```
