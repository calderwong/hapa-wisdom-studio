# Architecture

## One feature spine

The UI, API, and CLI share the same Python core and SQLite store:

```text
Browser UI ─┐
HTTP API ───┼── StoryStudio / WisdomEngine / CardCatalog ── SQLite + events
JSON CLI ───┘        │                 │             │
                     │                 │             ├─ SourceRegistry ── pinned S1-S6 custody (read-only)
                     │                 │             ├─ TagRegistry ── pinned catalog facets (read-only)
                     │                 │             ├─ AgentRegistryClient ── Hapa Agent Registry
                     │                 │             ├─ HermesAvatarExecutor ── hardened Hermes profile
                     │                 │             ├─ provider/model adapters
                     │                 │             ├─ Hapa Anvil export
                     │                 │             ├─ Overwind outbox
                     │                 │             └─ Lore / Second Brain writeback
                     │                 ├─ SemanticDistillationService
                     │                 │  ├─ HierarchyStore
                     │                 │  ├─ verified provider + trusted sealer
                     │                 │  └─ SemanticDistillationStore
                     │                 ├─ SemanticQualityHarness ── body-free reports + pinned synthetic replay
                     │                 ├─ CardAnswerService ── atomic 160-Card Semantic Ledger append
                     │                 ├─ CardGuidedStoryboardGenerator ── verified provider + StoryboardStore
                     │                 ├─ RevisionPassService ── deterministic gate + RevisionPassStore
                     │                 ├─ PartialMergeStore ── explicit human span selection + inert projection
                     │                 ├─ WriterGenerationStore ── accepted Card plan + exact Patch Preview + verified provider
                     │                 └─ BlindEvaluationStore ── delayed-unblinding A/B evidence
                     ├─ StoryboardStore
                     └─ ReverseOutlineStore ── exact source projection + inert reorder-plan ledger
```

No renderer owns private story truth. Every screen reads the same current
revision projections and can recover their immutable history.

## Runtime boundary

- Python 3.10+ standard library only for the MVP.
- Loopback bind by default on `127.0.0.1:8800`. Non-loopback startup requires
  explicit opt-in, a strong token, one exact HTTPS public origin, and readable
  TLS certificate/key files; the embedded server terminates TLS and has no
  plaintext fallback.
- Public `/health`; authenticated `/capabilities` and `/v1/*`.
- CLI/API clients use a bearer token. The local UI receives a same-origin,
  HttpOnly, SameSite session plus a session-bound CSRF proof. Browser mutations
  require exact Origin and `X-Hapa-CSRF`; bearer clients remain CSRF-independent.
  No credential is accepted in a URL.
- Before routing, the HTTP adapter enforces configured Host authority, absolute
  header/body read deadlines, per-client-IP global and route-class rates,
  route-specific Content-Length bounds, JSON media type, and no transfer
  encoding. JSON, static, SSE, and handled error responses share no-store,
  CSP, no-referrer, frame, MIME, cross-origin, and permissions protections.
- The optional Agent Registry reader accepts only a credential-free loopback
  origin. Its bearer token is loaded server-side from an environment variable
  or the file named by `HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE`; public
  documents expose only whether auth is configured, never the value or path.
- The optional Hermes executor likewise accepts only credential-free HTTP
  loopback origins, disables redirects, and loads its bearer token server-side
  from `HAPA_WISDOM_STUDIO_HERMES_TOKEN` or the file named by
  `HAPA_WISDOM_STUDIO_HERMES_TOKEN_FILE`.
- SQLite uses foreign keys, WAL, and append-only
  event/experience/revision/evidence-lineage tables. Runtime state defaults to
  `~/.hapa-wisdom-studio/`.
- Source custody paths exist only inside the Registry verifier. Public/model
  payloads contain opaque Hapa URIs, bounded locators, digests, and safe
  basenames—never an absolute root or `file://` URI.

## Source and projection boundaries

1. Original source files are immutable import evidence.
2. The frozen S1–S6 Registry is a digest-pinned, deterministically replayable
   public projection. Corrections append a Registry version; v1 never mutates.
3. The Tag Registry preserves all exact catalog labels and locators while
   exposing stable canonical tags plus Deck-category and Subdeck-family
   projections. Its four v1 inflection redirects and query-only aliases are
   audited; corrections append a Registry version rather than editing v1.
4. The Subdeck learning taxonomy preserves all 140 exact source labels and all
   160 Card mappings while adding a frozen, truth-labeled origin-writer
   curriculum. Its tracks, primary families, facets, order, and rationales are
   curation—not catalog fields—and deterministic replay is read-only.
5. Manuscript versions and source documents preserve content/digests.
6. Hierarchy manifests preserve stable source boundaries; split/merge corrections append and replay.
7. Story Objects have stable identities and append-only revisions.
8. Storyboard, Scene Card, and Beat artifacts have deterministic identities,
   sealed linear revisions, and a rebuildable current-head projection.
9. Semantic-distillation batches preserve the raw provider result, sealed exact
   source anchors, concrete runtime versions, immutable candidate envelopes,
   and body-free quote-quarantine audits when a valid provider candidate cannot
   be exactly grounded; human review decisions form a separate append-only
   linear chain.
10. All-Card coverage binds exactly 160 current Card revisions to bounded source,
   sealed provider invocations, and one atomic append-only Semantic Ledger batch.
11. Analysis Runs preserve bounded context, selected Card revisions, each
   logical roster binding beside its Agent Registry resolution, and output.
   Completed provider Councils also preserve one deterministic, digest-bound
   dissent synthesis: every disagreement remains unresolved, no preferred
   action is selected, and true tradeoffs route only to the human Creative
   Director. Synthesis validation precedes the single analysis transaction.
12. Avatar executor bindings, jobs, digest-linked events, and provider outputs
   are append-only. Job state is a projection; an output is sealed at most once.
13. Revision-pass tracks, policy snapshots, pass transitions, evaluations, and
    decisions are append-only. Their current pass and decision tail are
    rebuildable projections bound to one accepted-head branch and digest.
14. Card Run Records are sealed per Advocate.
15. Revision Transactions and Proposals separate advice from accepted change.
16. Card Experience and the event ledger preserve learning and decision history.
17. Evidence anchors seal exact owner, source-version, snapshot, hierarchy,
   Unicode-offset, quote-digest, and source-chunk bindings. Deterministic
   rebases and authenticated-human reviews are separate immutable chains;
   neither changes the original anchor, its owner, or the accepted head.
18. Card lifecycle governance seals strict semantic versions, exact prior/current
   Card revisions, immutable Experience/case evidence, explicit human approvals,
   retirement, and supersession. Draft, retired, and superseded Cards remain
   queryable while the governance routing projection excludes them by default.
19. Reader-profile revisions, randomized blind-evaluation sessions, exact-quote
   role results, private A/B mappings, and seals are append-only. Public
   pre-seal projections omit both manuscript version identities and preferences;
   sealing reveals evaluation evidence but cannot create a manuscript version,
   move the accepted head, or write canon. Standard surfaces permit human
   readers only until a trusted server-side sealed invocation verifier exists.
20. Reverse-outline plans and their event chains preserve both exact source
   order and proposed order against one accepted version/hierarchy snapshot.
   Undo and cancel append terminal events; neither projection nor planning can
   edit hierarchy, prose, canon, or the accepted head.
21. Writer-generation runs seal the exact accepted transaction, current head,
   Patch Preview revision, provider request/invocation, and requester/implementer
   identities before deterministic peer-branch materialization. Variants and
   completion seals are append-only; generated prose remains in project-scoped
   content artifacts rather than metadata events.
22. Current manuscript head, Character sheet, Storyboard heads, Card-answer
   coverage, semantic-review
   queue, board lanes, and health metrics are
   projections.

The Registry API/CLI adapters construct and audit the public projection before
returning it, then discard the private root. `replay` rebuilds the document from
pinned custody and requires the supplied, computed, rebuilt, and frozen digests
plus every entry digest to agree. The Registry surfaces do not open SQLite.
Catalog import performs the same verification before its transaction. An
identical re-import is revision-neutral; a deliberately versioned provenance
change produces new current Card revisions while historical revisions and runs
remain sealed. Unversioned v1 custody or projection drift fails closed.

The Tag Registry adapters likewise build and replay the projection without
opening SQLite. Public records contain only stable tag/category/family/alias
IDs, exact source labels, safe catalog metadata, digests, and opaque locators.
Its closed lookup, resolution, search, per-Card projection, and replay routes
never guess an unknown value and never write. Catalog import binds the Registry
and per-Card projection digests into each Card source digest, so an existing
pre-projection database receives append-only Card revisions on its first
migration; identical later imports are revision-neutral.

The Subdeck learning-taxonomy adapters likewise perform no Studio database
reads or writes. They use the pinned catalog custody by default, expose the
frozen taxonomy and source-manifest digests, and reject query fields, GET
bodies, unknown exact labels, source drift, and replay drift. Exact source
Subdeck labels remain source facts; curriculum placement remains explicit Hapa
Wisdom Studio curation. Hapa Anvil may evaluate the immutable envelope but does
not acquire origin or curation authority.

The semantic-quality adapters also bypass SQLite. Evaluation validates one
caller-supplied synthetic-public suite and optional threshold profile, then
returns only the core harness's body-free sealed report. The repository
reference is built in production code from three original CC0 synthetic cases,
evaluated against pinned suite/report digests, and replayed only from the exact
submitted report. No test fixture, manuscript, provider selection, or model
output is imported or read at runtime.

The evidence-anchor surface is project scoped and closed. Only anchor
create/get may return the exact sealed quote. Current, rebase, and review
responses retain canonical record/projection digests but redact quote text;
events and recovery contain no manuscript body. Trusted internal identities
stamp creation and deterministic rebase, while only the authenticated human
operator can append review records. These adapters never advance an accepted
head or edit an owner record.

The `CausalityGraphStore` is another origin-custody boundary. Its lazy local
tables hold immutable full graph revisions with idempotency and optimistic
parent bindings. API and CLI adapters rebuild the closed append request with a
path-scoped project, fixed authenticated-operator attribution, fixed
candidate-only authority, and a trusted request digest; caller-supplied actor,
project, canon, accepted-head, or authority fields are rejected. Reads validate
every sealed record before returning a current head.

Causal nodes and edges contain only stable IDs, digests, truth states, exact
evidence-anchor references, active hierarchy units, and project-owned Story
Object selections. The store does not read source prose and never infers a link
from sentence or event order. `and-then` remains explicit weak adjacency.
Cycles, contradictions, deterministic propagation paths, and first weak or
unsupported links are rebuildable diagnostics, not destructive cleanup.
Neither append nor replay/recovery can mutate canon, accepted prose, semantic
source records, or Avatar participation.

## Hapa integration ownership

| Capability | Origin/owner | Studio relationship |
| --- | --- | --- |
| Wisdom Card definitions and Experience | Hapa Wisdom Studio | Authoritative writer |
| Evidence anchors, rebase analyses, and review lineage | Hapa Wisdom Studio | Authoritative origin writer; current binding is a rebuildable projection, while replay/recovery are read-only |
| S1–S6 source Registry and opaque citations | Hapa Wisdom Studio | Authoritative frozen public projection over pinned local custody; read-only API/CLI |
| Wisdom tag Registry and canonical facets | Hapa Wisdom Studio | Authoritative replayable projection over exact catalog labels; read-only UI/API/CLI |
| Subdeck learning taxonomy | Hapa Wisdom Studio | Authoritative frozen origin-writer curriculum over exact source labels; read-only API/CLI, with Hapa Anvil as consumer only |
| Semantic extraction quality reference and report | Hapa Wisdom Studio | Authoritative digest-pinned synthetic self-check; Hapa Anvil may evaluate/consume it, but a PASS is not active-model certification |
| Source-synchronized reverse outline and reorder-plan lineage | Hapa Wisdom Studio | Rebuildable accepted-source projection plus authoritative append-only inert plan/event records; no manuscript or hierarchy apply authority |
| Partial human selection, discard follow-up, and causal projection lineage | Hapa Wisdom Studio | Authoritative append-only decision custody over exact Patch Preview operations; the projected candidate is read-only and requires a separately authored derived BranchDiff and head decision |
| Bounded Writer generation run, variant, and completion custody | Hapa Wisdom Studio | Authoritative proposal-only custody over external provider compute; exact permissions and trusted reconstruction remain Studio-owned |
| Editable Rewrite Variant root, revision, rollback, and peer-branch custody | Hapa Wisdom Studio | Authoritative append-only editorial proposal custody over one exact Writer source; never accepted prose or provider authorship |
| Card standards and forging | Hapa Anvil | Optional evaluator/forge consumer |
| Acknowledged universal Card history | Hapa Overwind Postgres | Planned subscriber adapter |
| Search/facets/hot adjacency | Overwind Elasticsearch/Redis | Rebuildable projections only |
| Agent identity, Avatar status, and public capability advertisement | Hapa Agent Registry | Implemented optional loopback discovery/resolution client; read-only and discovery-only |
| Bounded Avatar run lifecycle | Hermes API server | Implemented optional executor; explicit hardened-profile binding, proposal-only output, append-only Studio custody |
| Local inference | LLaDA/MLX/Hapa model nodes | Planned bounded agent adapter |
| Lore/canon promotion | Hapa Lore | Explicit approved writeback only |
| Long-form retrieval/lineage | Hapa Second Brain / Lance | Planned indexed context adapter |
| Task coordination | Overwatch Kanban / Quest Keeper | Canonical append-only app board |

## Agent Registry boundary

The Registry owns stable agent identity and the permission-filtered
`hapa.registry-business-capability.v1` advertisement. The Studio owns the
logical writing role, run roster, manuscript authority, and execution truth.
Those concerns remain separate:

1. A roster seat supplies an explicit `registryAgentId`, a logical `role`, and
   optional `requiredCapabilities`.
2. The loopback client verifies an exact active Registry record and normalizes
   public capabilities, action/artifact types, Avatar status, Registry API
   version, check time, and a record digest.
3. A successful result is `eligible-not-invoked` with only `discovery`
   authority. Business capability advertisements never grant manuscript, Card,
   canon, terminal, filesystem, provider, or external-mutation authority.
4. Actual participation requires a later concrete executor invocation recorded
   on the run. Until then, run participants remain empty and Avatar
   participation remains `not-invoked`.

Disabled, missing-credential, offline, malformed, identity-mismatched,
inactive, and capability-mismatched states fail closed. They preserve the
requested role and safe reason code, but expose no resolved `actorId`, no
execution claim, and no implicit role-template fallback.

## Hermes Avatar executor boundary

`HermesAvatarExecutor` connects Registry identity to execution without merging
the two authorities:

1. The Studio first requires an exact resolved Registry identity, a separate
   logical role, and one advertised capability. It then appends a binding to one
   Hermes API-server profile, expected model, concrete provider/model versions,
   and the Registry record digest. A role template cannot be bound.
2. The binding requires an exact operator attestation that the endpoint is
   dedicated to the profile, MCP is disabled, plugin suppression is verified,
   and the hardened configuration has a SHA-256 digest. Disablement appends a new
   binding revision; history is never overwritten.
3. Tool authority defaults to deny and every built-in role starts empty. Only
   the read-only `clarify` and `session_search` toolsets may be opted in. Terminal,
   filesystem, file, browser, web, code execution, delegation, MCP, media, and
   external mutation remain forbidden.
4. An explicit probe authenticates to the loopback Hermes origin and verifies
   health, the complete run/status/SSE/stop/approval lifecycle, exact profile
   and model identity, and effective toolsets. A stored binding without a
   successful current probe is not execution readiness.
5. Start appends an immutable Studio job and submits one Hermes run with a stable
   session identity derived from Registry actor, project, base version, mode,
   and role. Remote status and only closed, bounded, public SSE observations
   append digest-linked events. Invalid events leave a digest-only receipt and
   trigger an authority-gated stop without claiming prior effects were prevented.
6. Human approval is limited to one-run `once` or `deny`; persistent approval is
   rejected. Cancellation and timeout request remote stop and append their own
   non-success terminal evidence. Offline, mismatch, rejection, and failure
   never trigger an implicit fallback.
7. `reasoning.available` is reduced to public availability metadata with
   `contentPersisted: false`; chain-of-thought content does not enter Studio
   storage.
8. On remote completion, trusted code rechecks the accepted head, exact source
   quotes, actual tool use, identity/version provenance, and proposal-only
   authority through `hapa.avatar-provider-response.v1`. Only then is one output
   sealed and participation recorded as `verified-executed`. Invalid output is
   `invoked-output-rejected`, not participation.
9. Replay verifies event parent-digest continuity and the sealed response digest
   without writing. Bindings, jobs, events, and outputs have no update/delete
   path.

Hermes does not own identity, role assignment, manuscript authority, canon, or
the Studio ledger. The Registry does not own runtime execution. The Studio owns
their explicit binding, the proposal-only policy, and the durable truth about
whether an invocation merely started, failed, or reached sealed completion.

## Observable Avatar Council boundary

`AvatarCouncilStore` is a local composition layer over existing executor jobs,
not another executor. It accepts one to three ordered jobs and persists an
append-only Council definition, event chain, roster projection, dissent
projection, and optional aggregate seal. It never calls Registry or Hermes and
has no binding, probe, start, approval, cancellation, apply, merge, canon, or
accepted-head mutation path.

The projection independently revalidates each job's event replay, sealed
provider response, immutable request binding, and exact allowed external-start
Tool Authority record. Council creation and sealing require their own
`propose/avatar-execution` authority records. Failed and partial seats remain
visible; aggregate sealing is all-or-nothing, requires unique result digests,
and cannot turn Registry eligibility or incomplete execution into verified
participation. Card Lab, API, and CLI render the same projection.

Repository tests substitute an in-memory lifecycle only. Consequently this
boundary is contract-verified but does not claim a production Hermes profile,
live binding, token, probe, run, or real Avatar participation.

`AvatarCouncilRecoveryStore` adds a separate linear retry lineage without
widening that boundary. Once every parent seat is terminal, it may append one
command that replaces all incomplete seats with already-recorded executor jobs
whose Card, Registry actor/capability, Context, mode, and accepted base match
exactly. The command is durable before local successor materialization, so a
restart can finish the deterministic child link exactly once. Original jobs,
partial results, result seals, failures, dissent, and Council rows remain
immutable. Recovery never calls Hermes or Registry, claims remote cancellation,
duplicates Experience, or writes Story state, canon, or the accepted head.

## Provider boundary

The built-in deterministic engine is useful even with all Hapa model nodes
offline: it creates context packets, routes candidate Cards, extracts exact
source spans, computes honest scaffolding, and packages an agent handoff. It
does not claim literary authorship.

The provider interface accepts a versioned Context Packet, selected Card
revision, role/authority envelope, model/prompt/tool version, and output schema.
The model returns semantic judgments plus exact unique source quotes. The
trusted adapter derives offsets, hashes, literal Card anchors, bounded target
fields, and guardrail text, then validates the complete evidence,
counterevidence, confidence, advice, preservation, success-test, and provenance
record. Providers never mutate the accepted head; they create Proposals.

Provider verification is capability-specific. The Card protocol and semantic
router use their bounded canaries. Semantic distillation additionally requires
`hapa.semantic-distillation-canary.v1` against the same concrete provider,
adapter, and model versions. That distinct canary must return a supported causal
candidate from a fixed source fixture, pass the closed provider-result contract,
survive exact unique-quote sealing, and produce a replay digest. Its request,
prompt, response, sealed-batch, and aggregate verification digests are retained
with the probe. Card/routing readiness may remain true when this extra canary
fails; semantic-distillation readiness does not.

All-Card answers and Storyboard generation are independently verified as well.
`hapa.card-answer-canary.v1` requires all four evidence states, exact citations,
no tools, and complete current Card-revision bindings. The Card-guided
Storyboard canary requires meaningful causally connected Beats, exact source
anchors, semantic-candidate and sealed Card-protocol provenance, and separate
alternatives. Their readiness projections are `cardAnswerCoverage` and
`storyboardGeneration`; success or failure in one does not imply the state of
the other provider capabilities.

Bounded Writer generation has another independent readiness projection,
`writerGeneration`, for `wisdom.writer.generate-bounded-variants@1.0.0`. Its
canary requires multiple real slot changes, distinct candidates, exact supplied
guard evidence, closed output, zero tools, and proposal-only authority under the
exact Writer prompt/model/adapter artifact. Card, semantic-distillation,
all-Card, or Storyboard readiness cannot substitute for it.

## Semantic-distillation boundary

`SemanticDistillationService` joins a current manuscript hierarchy projection,
the verified provider runtime, the trusted semantic sealer, and the append-only
review store:

1. Planning accepts book, part, chapter, scene, beat, or span scale and returns
   only units at or below the 24,000-character invocation boundary.
2. When a requested unit is oversized, planning substitutes bounded Beat
   descendants, or bounded Span descendants only when the unit has no Beats.
   Each selected unit is still one independent invocation; there is no
   deterministic or heuristic fallback.
3. The provider receives one exact hierarchy-unit source snapshot and returns
   semantic judgments plus raw verbatim quotes only. It cannot supply trusted
   offsets, hashes, internal IDs, canon status, or authority fields.
4. The trusted sealer requires each scope/evidence/counterevidence quote to
   occur exactly once, derives both unit and manuscript offsets, and binds every
   envelope to manuscript, hierarchy manifest/projection, unit, provider,
   adapter, model, prompt, and request/result digests.
5. The run service quarantines a structurally valid candidate when any quote is
   absent or ambiguous. It never fuzzy-matches or repairs the quote. Exact peers
   seal normally; a body-free digest/reason audit and all sealed peers commit in
   one transaction. When every candidate fails, an audit-only zero-candidate
   batch preserves the failed provider attempt. The canary continues to use the
   strict all-or-nothing sealer.
6. The store appends immutable batches and candidates. Human decisions append
   in a strict compare-and-supersede chain as `confirm-candidate`, `reject`,
   `defer`, or `needs-revision`. Confirmation projects only
   `confirmed-candidate-not-canon`; this subsystem exposes no canon-promotion or
   accepted-manuscript write.
7. Replay re-seals one batch against the stored manuscript unit. Recovery checks
   every batch, candidate projection, and review parent without repairing or
   writing state.
8. Incremental planning compares an immutable target version to an explicit or
   parent base version. Its reuse identity is exact unit type, title, content
   digest, and an ID/offset-independent radius-one neighborhood digest made from
   structural ancestors plus immediate predecessor/self/successor digests.
9. An unchanged uniquely matched unit can reuse only the latest prior batch that
   passes deterministic replay. Trusted code copies the original raw semantic
   material, changes only the request binding, reseals current-version candidate
   revisions, and records source-to-target candidate mappings. It never copies a
   human review decision or claims a new provider invocation.
10. A content change invalidates itself and its two local neighbors. Missing or
    ambiguous reuse sources recompute. All provider calls finish before one
    transaction appends every target batch and the digest-sealed incremental-run
    ledger, so a failed invocation leaves no partial target projection.
11. Incremental status, replay, and recovery are body-free and read-only. They
    expose digests, IDs, counts, actions, and lineage—not manuscript text or raw
    provider results—and cannot mutate canon or the accepted head.

Provider/model participation is recorded as `provider-model`. Avatar
participation remains `not-invoked`; Agent Registry discovery does not alter
that truth boundary.

## Cross-object semantic-review boundary

`SemanticReviewWorkbench` is a projection-and-lineage plane over immutable
records owned elsewhere. It catalogs every Story Object revision, semantic
claim/relationship/Card-answer revision, sealed provider-distillation
candidate, and review-derived candidate without copying or editing its source.
The projected identity is `(sourceKind, revisionId, revisionDigest)` plus exact
manuscript/hierarchy bindings and inherited evidence-anchor digests.

Authenticated humans may append `accept`, `reject`, `correct`, `merge`, `split`,
or `supersede` operations through the UI, API, or CLI. All adapters use the same
closed command validator and append-only store. Each record binds the expected
review head and parent digest, resolved source documents, derived outputs,
human actor, authority flags, and a deterministic record digest. Cross-class or
cross-version merges, stale source digests, fabricated anchors, invalid Card
revisions, forked parents, and non-human actors fail before a write.

Rebuild starts from the source owners and replays every review record. It
recomputes record and derived-candidate digests, validates exact source
documents and the entire parent chain, and then derives current dispositions
without deleting history. Rejected, corrected, merged, split, and superseded
candidates remain selectable and recoverable; derived candidates can receive
later decisions. Individual replay and project recovery are read-only.

This plane has no method that mutates Story Objects, semantic assertions,
provider candidates, Card answers, canon, the accepted manuscript head, or an
external system. An accepted review disposition is therefore
`accepted-non-canon`, never a canon promotion.

## All-Card answer boundary

`CardAnswerService` combines the current manuscript/hierarchy projection, all
160 current Wisdom Card revisions, candidate-only semantic context, the distinct
Card-answer provider gate, trusted exact-quote sealing, and `SemanticStore`:

1. Planning selects one to sixteen non-overlapping bounded hierarchy units and
   freezes the accepted-head, manuscript, hierarchy, source, catalog, and exact
   Card-revision-set digests. Large manuscripts require explicit unit selection.
2. The 160 Cards are partitioned into bounded provider requests, each carrying
   no-tools, provider-inference-only authority. Planning performs no inference
   and no write.
3. Every answer is classified as `supported`, `conflicting`,
   `insufficient-evidence`, or `not-applicable`. The status contract determines
   whether exact evidence, counterevidence, or a stated evidence gap is required;
   every answer also carries confidence, applicability rationale, and explicit
   alternatives.
4. The provider may supply semantic text and verbatim quotes only. Trusted code
   derives offsets and digests and rechecks Card revisions, source scope,
   accepted head, hierarchy, runtime versions, verification artifacts, and
   no-mutation authority.
5. Every planned request and all 160 unique Card/revision identities must
   validate before `SemanticStore` appends anything. Identity, provenance, or
   drift failures remain zero-write. An answer whose evidence is malformed,
   fabricated, ambiguous, or cannot bind one stable source chunk is quarantined
   independently: no provider quote or prose is promoted, and trusted policy
   emits zero-confidence `insufficient-evidence` for that Card.
6. One body-free digest/reason/count audit travels with each invocation and each
   immutable Card-answer event. The single atomic batch still contains exactly
   160 revisions, preserving valid answers and provider/model/Card-revision
   provenance while making quarantine origin explicit.
7. The strict v2 coverage projection derives every count from an ordered,
   digest-sealed set of exactly 160 current Card revisions. Current provider
   answers keep their four statuses; a missing or stale binding projects a
   fifth `not-yet-evaluated` status and stale identity is reported without its
   provider body. Unknown (`insufficient-evidence`) and Coverage debt are
   first-class views. Exact activation-bundle/Deck/Subdeck/tag facets never
   infer membership.
8. Exploration ordering cannot bury defects: conflicting evidence and trusted
   evidence quarantine sort before Unknown and not-yet-evaluated Cards. The
   UI/API/CLI read path exposes accepted evidence, body-free quarantine audit,
   and provider provenance while retaining no rejected provider text. A later
   run appends linear superseding revisions rather than editing prior answers.

These records are provider hypotheses, not canon, human acceptance, prose
changes, or Avatar participation. The provider/model is recorded as such and
cannot mutate the accepted head or external state.

## Storyboard boundary

`StoryboardStore` is an architectural planning plane, not accepted prose. A
deterministic artifact identity owns one sealed linear revision chain for
`storyboard`, `scene-card`, or `beat`. Typed payloads may link current source
hierarchy units, Story Objects, exact Card revisions, analysis runs,
parent/alternative artifacts, and causal peers in the same project. Every
decision or content edit appends a revision. A stale expected parent fails before
writing.

`CardGuidedStoryboardGenerator` is the implemented provider path into that same
store. A read-only input projection exposes the current hierarchy units,
non-rejected semantic-candidate revisions, eligible sealed Card protocol runs,
and Characters. An explicit request selects those inputs and binds the distinct
Storyboard canary, accepted manuscript head, prompt, provider, adapter, and model.
The provider returns one to three separate proposals. Trusted validation seals
exact source anchors, requires semantic/Card provenance, validates Character and
causal targets, keeps alternatives separate, rejects cycles and shallow
first-sentence placeholders, and preserves unsupported values as explicit
unknowns with evidence gaps.

Valid proposals append only `proposed` Storyboard, Scene Card, and Beat
revisions. Scenes preserve goal, pressure, conflict, decision, state change,
residue, reader yield, Characters, and causal links. Beats additionally preserve
purpose, character intent, action, obstacle, and turn. Provider/model
participation remains distinct from Avatar participation. Generation performs no
accepted-head, canon, prose, or external mutation; human decisions remain a
later explicit revision.

Recovery replays every record digest and may repair only the rebuildable
current-head pointer of a valid chain. It cannot repair immutable history or move
the accepted manuscript head. The UI, API, and CLI all use these same store
operations.

## Reverse-outline boundary

`ReverseOutlineStore` is a read projection over the accepted manuscript
hierarchy plus an append-only proposal ledger. It emits one source-backed card
for each active Scene and Beat. Each card binds the exact manuscript
version/digest, hierarchy manifest/projection/revision, stable unit/parent,
Unicode offsets, source chunk IDs, and content digest. A current Storyboard
artifact contributes analysis only when it binds exactly one active unit on
that same projection; other artifacts remain visible as planning-only cards and
cannot participate in source-order proposals.

The projection always carries goal, conflict/pressure, decision/change,
residue, and reader yield. Missing analysis is represented by explicit Unknown
text. It is never filled from adjacency or generic heuristics.

Reorder creation uses a closed compare-and-append request. The submitted
original order must exactly equal the active hierarchy group; proposed order
must preserve membership. The immutable plan seals both orders, per-unit source
bindings, derived positions, a branch key, and `applicationStatus: not-applied`.
The initial proposed event is written atomically. Undo and cancel require the
exact current event ID/digest and append one terminal event. Update/delete
triggers protect both tables, while replay verifies the record seals and parent
chain. An accepted-head advance makes the plan historical, not rebased.

No reverse-outline code path invokes a provider or Avatar, creates a branch
snapshot/diff, applies text, changes a hierarchy correction, or calls the
accepted-head decision path. The browser's drag and keyboard operations first
stage only local order; persisted work uses the same plan/event operations as
API and CLI. Exact source opening revalidates version, hierarchy digest, stable
unit, offsets, and content digest before slicing the plain manuscript. See
`REVERSE_OUTLINE.md`.

## Revision-pass boundary

`RevisionPassService` and `RevisionPassStore` provide a deterministic safety
plane between proposed changes and any future rewrite/apply workflow. The policy
freezes six ordered scales: `macro-architecture`, `story-sequence`,
`scene-design`, `beat-dynamics`, `prose-shaping`, and `line-proof`. Each pass
owns an explicit set of target types and proposal operations, preventing a
caller from relabeling a micro edit as whole-story work or silently skipping
larger unresolved choices.

1. Starting a track snapshots the current accepted manuscript version, digest,
   and branch into `hapa.revision-pass-policy.v1`, then appends the transition
   root. It does not create a manuscript branch or copy prose.
2. Target discovery derives current Book/Part/Chapter/Scene/Beat/Span identities
   from `HierarchyStore` and derives paragraph/sentence targets with exact source
   digests. Every submitted target must match that current catalog exactly.
3. Evaluation accepts only a proposal-state Revision Transaction with bounded
   action, allowed operations, protected invariants, rollback reference, and one
   to one hundred exact suggestions. It invokes neither provider nor Avatar.
4. Native current-pass work appends `eligible-proposal`. Finer-pass work appends
   the complete preserved suggestion as `deferred` with a scheduled pass.
   Coarser-pass work and work outside the transaction/pass fail closed as
   `blocked`. Acceptance, apply, overwrite, history deletion, canon promotion,
   external mutation, and Avatar invocation are never authorized.
5. A safe cross-pass suggestion may be classified `exception-proposal` only
   when an explicit human provides a time-bounded experiment tied to the exact
   target and operation, with a hypothesis and stop rule. The exception cannot
   expand transaction authority or override the never-authorized set.
6. Pass movement appends one adjacent forward/backward transition. A changed
   accepted head makes the policy stale; only an explicit same-pass rebase can
   append a new policy snapshot bound to that head.
7. Compare-and-append checks cover the expected transition ID, decision-tail
   digest, policy/base digests, target digest, and branch. Stale state fails
   before the atomic evaluation-and-decision append.
8. Replay validates a stored evaluation against its immutable policy, preceding
   decisions, accepted-head binding, and result digest without writing. Recovery
   replays all policy, transition, evaluation, and decision chains read-only.

The store uses separate immutable tables for tracks, policy snapshots,
transitions, evaluations, and decisions, with database triggers forbidding
update or deletion. Current pass and decision-tail fields are derived views, not
authority. Every record repeats the proposal-only boundary: no acceptance,
manuscript/head/canon mutation, external mutation, provider inference, or Avatar
participation occurred.

## Novel-scale storage and revision control

Accepted and candidate manuscript versions retain current text in SQLite for
the self-contained local runtime, while durable large snapshots and canonical
unified diffs also use a content-addressed artifact store. SQLite artifact rows
hold project-scoped references, media/encoding classification, byte counts,
SHA-256 digests, safe attributes, and append-only lineage; blob bytes live below
the configured artifact root and deduplicate by digest. Read, replay, verify,
export, bundle restore, branch creation, diff proposal, and rollback proposal
all re-hash bytes before trust. Ordinary lineage events carry opaque references
and digests, never embedded manuscript bodies.

`revision_branches` binds an immutable baseline version/digest/snapshot.
`revision_branch_diffs` forms a sealed linear chain whose entries include exact
Unicode-code-point scope, changed spans, affected story-object IDs, semantic
effects and continuity risks, an unaccepted candidate version, and target/diff
artifact references. `revision_rollback_proposals` is likewise inert.
`revision_head_decisions` is the only accepted-head mutation path: it requires
an authenticated human actor plus atomic expected-head and decision-tail checks,
and acceptance appends a new version instead of modifying a baseline or
candidate. Project lineage events are hash-linked and metadata-only. Recovery
replays every branch, diff artifact, rollback target, decision, accepted head,
and event chain without writing.

`patch_preview_proposals` and `patch_preview_revisions` add an inert review
plane over those immutable BranchDiffs. Creation replays the canonical diff and
re-reads both content-addressed snapshots; each append seals the complete set of
immutable span selections plus optional modular `/payload/` Story Object state
proposals. Optimistic parent bindings, idempotency, and database triggers make
the revision chain append-only. Global events and list projections are
metadata-only; exact prose appears only in an authenticated project-scoped
preview read.

Impact is derived independently from exact source/hierarchy intersections,
current Story Object chunks and active edges, Scene-bound narrative threads,
and accepted-head Timeline, Knowledge, World, and Continuity records. Caller-
declared BranchDiff effects remain a separate `declared-only` channel. Candidate
continuity is not inferred. The same store serves UI, API, and CLI; it has no
trial/apply/accept/provider/Avatar call path and verifies that accepted head and
Story Object state remain unchanged across every append.

`partial_merge_transactions` binds one exact accepted-head version/digest,
immutable branch record/tail, full BranchDiff record, current Patch Preview
revision/impact tail, and every referenced Story Object revision.
`partial_merge_revisions` appends complete human accept/discard selections,
exactly covered discard follow-up records, a deterministic accepted-subset
projection digest, and a seven-step hash-linked causal chain. Update/delete
triggers make both tables immutable. A separate database trigger rejects an
`accept` row in `revision_head_decisions` for the bound original full diff, and
the service performs the same check before materialization.

Creation and revision recheck every source binding both before and inside the
write transaction. Every Patch Preview operation must appear exactly once; no
preview-excluded operation may be accepted, exact prose/state paths may not
overlap, and genuine partial prose selection requires at least one accept and
one discard. Every discard is covered exactly once by a bounded embedded
follow-up record; accepted operations are forbidden and external dispatch is
never performed. Revisions bind the current parent digest and use caller-stable
request/idempotency identities, so concurrency races fail without partial
writes while exact retries remain replayable after later source movement.

Detailed reads reconstruct the accepted subset in one ordered pass over the
immutable baseline and accepted exact spans, then expose baseline, projected,
original-target, and projected unified-diff text only inside the authenticated
project scope. No snapshot or branch is materialized. List, event, replay, and
recovery envelopes remain body-free; replay verifies every selection against
the bound Patch Preview operation, ticket coverage/digests, causal chain,
source artifacts, and projection. Recovery repeats that audit for all project
transactions without repair or mutation. UI, API, and CLI use the same store.
Provider inference and Avatar participation are always `not-invoked`.

`writer_generation_runs`, `writer_generation_variants`, and
`writer_generation_completions` form the bounded prose implementation plane.
It is downstream of Patch Preview and cannot widen its authority. A run is
eligible only when the Revision Transaction and proposal carry a complete
human acceptance and separation-of-duty chain, the transaction base equals the
current accepted head, the requested operation is authorized, the exact Patch
Preview revision is current, at least one prose span is selected, no story-state
operation is selected, and every protected invariant is bound in order to exact
outside-span anchors. Unresolved Card Council dissent blocks generation.

The provider request exposes only sealed Card guidance, numbered slot text,
bounded neighboring context, requested variant count, and preservation guards.
Provider adapters use a distinct closed result schema and a separately current
Writer canary; another operation's verification is insufficient. Runtime
provider/model/adapter/prompt identity must match the exact verification
artifact, tools are forbidden, and provider-model is never Avatar identity.

Trusted construction applies one replacement to every selected slot against the
immutable accepted snapshot. It calculates target offsets and digests, proves
all untouched regions byte-for-byte identical, requires supplied guard evidence
and replays each guard verbatim, rejects no-op and duplicate candidates, then
stores one snapshot/diff/branch per alternative. These checks prove mechanical
scope and quote preservation, not literary or semantic quality; all such fields
remain explicitly pending independent evaluation. Provider invocation custody
precedes materialization, allowing deterministic retry after interruption with
no second provider call. Update/delete triggers, metadata-only events, replay,
and read-only recovery preserve durable lineage. There is no implicit merge,
apply, accepted-head, canon, story-state, external, or Avatar mutation path.

`rewrite_variants` and `rewrite_variant_revisions` form a separate editorial
custody plane above `writer_generation_variants`. A root binds the exact Writer
variant and generation records, accepted base and head digest, Patch Preview and
BranchDiff target, selected Card revisions and sealed protocol runs, semantic
evidence digests, provider/model invocation, and any exact Enhance or Generate
Mode receipt. The initial revision points to the original Writer branch without
copying its authorship claim into a new Writer record.

Requester edits append full proposal revisions. The request supplies replacement
text and rationale for every original source slot exactly once; trusted code
reconstructs the candidate from the accepted snapshot, proves all outside bytes
unchanged, and materializes a separate content-addressed target, diff, and peer
branch. Rollback appends an exact historical pointer. Both edit and rollback
projections declare `rewriteRevisionEligible: false`: the Continuity Sentinel
continues to accept only exact WIS096 Writer lineage unless a future explicit
adapter creates a new sealed Writer variant.

Both tables reject update and delete. Exact idempotency, optimistic parent
digests, pre/post accepted-head checks, branch replay, and body-free events make
normal retry deterministic. Recovery audits seals, source/Mode/revision chains,
candidate reconstruction, and BranchDiff artifacts, then reports stale roots or
interrupted orphan `rewrite-branch-*` materializations without repair. This
plane has no merge, apply, accepted-head, manuscript-version, canon, Story state,
Card Experience, external-write, provider-invocation, or Avatar authority.

## Closed Tool Authority plane

`ToolAuthorityStore` is the common role/action boundary above Mode execution,
partial selection, revision-branch creation, bounded diff and rollback proposal,
accepted-head decisions, and every Hermes POST. Its positive-only policy
separates `read`, `propose`, `branch`,
`merge`, `publish`, and `external-mutation`; an omitted role/action/scope triple
is a denial, and neither a caller nor a human authorization document can widen
that matrix. Accepted-head merge requires a resolved authenticated human.
Publish and external mutation additionally require a fresh one-time human
authorization bound to the same actor, role, action, scope, and exact target.

Every reached allow or deny appends one `tool_authority_audit` row. The row
stores only stable identifiers, closed classifications, policy bindings, and
digests for the request, expected state, external origin, and exact target.
Rich request material is hashed before the boundary; manuscript text, prompts,
rationales, credentials, remote bodies, and private reasoning never enter this
ledger. Update/delete triggers enforce append-only custody, while sequence and
record digests create one global chain. Exact retry returns the prior record;
reusing the idempotency key for different work appends a denial.

Authority is necessary but never sufficient. The store decides immediately
before the domain boundary, then existing current-head, ownership, lineage,
Card, provider, and schema checks still run. Audit records keep
`externalMutationPerformed: false`; downstream domain receipts or Avatar events
alone describe completed effects. A denied Avatar start contacts no external
node. Timeout cancellation is attributed to the authenticated refresh caller,
not impersonated as the job creator.

Authenticated policy/audit reads cross the same `read` boundary. UI, API, and
CLI call one surface module for list, inspect, replay, and read-only recovery;
there is deliberately no reusable grant token or generic dispatch endpoint.
Replay verifies record shape and seal, identity, target, request, authorization,
policy, mirrored storage columns, and hash-chain parent without reenacting work.

## Durable AI job coordination plane

Novel-scale semantic, Card, Storyboard, and bounded rewrite work is projected
from five append-only SQLite relations: `ai_jobs`, `ai_job_attempts`,
`ai_job_events`, `ai_job_checkpoints`, and `ai_job_outputs`. Update and delete
triggers reject mutation. A job stores its closed request, exact ordered plan,
and handler state with independent digests; state is replayed only from its
hash-linked events.

One worker claims one linked attempt and executes one exact plan unit at a time.
A successful unit output is sealed as a checkpoint before the next unit starts.
Later attempts skip every previously successful unit, while failed checkpoints
remain historical evidence. Semantic candidates and Card-answer provider
invocations are checkpointed before their append finalizers; Storyboard
provider output is checkpointed before deterministic artifact materialization;
Writer generation retains its domain invocation-before-materialization seal.

The process-local worker launcher is only execution convenience. Durable state
is process independent. Startup or explicit recovery closes stale `running`
attempts append-only as `partial`, `failed`, or `cancelled`, and an explicit
resume appends a child attempt. Cooperative cancellation rejects a late local
result but never asserts that remote provider computation stopped.

The job plane has coordination authority only. Handler outputs remain candidate
or proposal domain records; completion cannot accept prose, move the accepted
head, promote canon, append Card Experience, or establish Avatar participation.
Any provider or actor attribution shown by a handler must come from that
handler's separately validated execution evidence.

Version-specific evidence anchors and incremental re-distillation build on this
foundation. Anchors carry version ID, hierarchy unit, Unicode offsets, quote
digest, and boundary context; changed or ambiguous spans require human review.
Incremental re-distillation should reuse unchanged units and update only
downstream dependency neighborhoods.

## Rebuild and recovery

The system should be able to rebuild:

- Card current revisions from `card_revisions`;
- Card health from `card_experiences`;
- current Character/Scene/etc. state from `story_object_revisions`;
- Storyboard/Scene Card/Beat heads from sealed `story_artifact_revisions`;
- source-backed reverse-outline cards from the accepted hierarchy and exact
  Storyboard heads, plus plan state from immutable `reverse_outline_plans` and
  `reverse_outline_plan_events`;
- semantic candidate and review projections from sealed
  `semantic_distillation_batches`, `semantic_distillation_candidates`, and
  `semantic_distillation_review_decisions`;
- causal graph heads, selection indexes, and diagnostics from immutable
  `causality_graphs` and `causality_graph_revisions`;
- current 160-Card answer coverage from append-only
  `semantic_assertion_revisions` of type `card-answer`;
- Avatar job status from immutable `avatar_execution_jobs`,
  `avatar_execution_events`, and sealed `avatar_execution_outputs`;
- revision-pass current scale, policy/base binding, evaluation history, and
  decision tail from immutable `revision_pass_tracks`,
  `revision_pass_policy_snapshots`, `revision_pass_transitions`,
  `revision_pass_evaluations`, and `revision_pass_decisions`;
- artifact references and blob integrity from `content_artifacts` and
  `content_artifact_references` plus verified content-addressed bytes;
- revision branches, diff chains, rollback proposals, accepted-head decisions,
  and revision lineage from `revision_branches`, `revision_branch_diffs`,
  `revision_rollback_proposals`, `revision_head_decisions`, and
  `revision_branch_lineage_events`;
- exact patch proposal history and dependency-impact replay from immutable
  `patch_preview_proposals` and `patch_preview_revisions`;
- exact human partial-selection lineage, discard follow-up records, causal
  chains, and deterministic read-only projections from immutable
  `partial_merge_transactions` and `partial_merge_revisions`;
- bounded Writer runs, inert peer variants, completion seals, branch artifacts,
  and interruption state from immutable `writer_generation_runs`,
  `writer_generation_variants`, and `writer_generation_completions`;
- editable bounded proposal roots, exact revision chains, explicit rollback
  pointers, and isolated peer-branch bindings from immutable
  `rewrite_variants` and `rewrite_variant_revisions`;
- Tool Authority decisions, exact body-free targets, resolved identities,
  allow/deny reasons, and their global integrity chain from immutable
  `tool_authority_audit` rows;
- durable AI job state, attempt ancestry, exact completed work, cancellation,
  output lineage, and interrupted-attempt recovery from `ai_jobs`,
  `ai_job_attempts`, `ai_job_events`, `ai_job_checkpoints`, and
  `ai_job_outputs`;
- board/current ticket state from ticket and decision events;
- accepted manuscript head from manuscript versions and explicit decisions;
- Overwind/Elasticsearch/Redis projections from the origin outbox.

Destructive delete is intentionally absent from the MVP API.

## Desktop release and service boundary

The macOS desktop lifecycle ships one content-addressed `.hwsbundle`, not a
Python package that reaches back into the source checkout for `web/`. Each
immutable release contains the complete Python app, exact tested web bundle,
portable schemas, node manifest, credential-safe service/control runners, and
human `.command` menu. A closed manifest seals every file, the aggregate
payload, the aggregate web bundle, and the derived release ID. Installation
extracts only verified regular files into a versioned private directory and
atomically moves a `current` symlink.

The LaunchAgent executes a stable runner with one private config-path argument.
The bearer value is absent from the plist, argv, renderer, URLs, and logs. The
runner verifies the active release before importing it, validates the private
authentication file, reads the token into memory, and points the server at that
release's packaged web root. Both control and service runners fail closed on
installed-payload drift.

Application releases and durable story truth have separate lifecycles. The
database, token, manuscripts, artifacts, logs, and backups are never bundled or
stored below a release directory. Upgrade and rollback stop the managed
LaunchAgent, create a consistent integrity-checked SQLite backup, switch code,
and require the public health identity. A failed health gate reactivates the
previous code/config/runtime without restoring an older database. Automatic
snapshot restore is forbidden because it could erase append-only events written
after the snapshot.

Launch/stop/restart/reload/repair/upgrade/rollback actions append to a separate
hash-linked private lifecycle ledger. It coordinates code and service state
only; it is not manuscript, Card, Experience, job, canon, or Avatar authority.
Port conflicts distinguish the managed Studio, an unmanaged Studio, and an
unrelated listener. The lifecycle never kills or adopts an unknown process;
bounded open-port repair is explicit and recorded. See
`docs/DESKTOP_LIFECYCLE.md`.

## Project portability plane

Project portability is distinct from whole-workspace disaster recovery and from
body-free memory manifests. A consistent source snapshot is reduced by declared
relational reachability: project-owned rows are roots; referenced parent rows
preserve Cards and immutable lineage; child rows are admitted only when they do
not cross the selected `project_id`. Aggregate events for selected stable IDs
are retained. The resulting private SQLite projection must pass integrity and
foreign-key checks before it is packaged. Public scope derives a redacted,
non-restorable summary from that same verified projection. Every archive member
and the canonical manifest are SHA-256 sealed. Restore is offline and refuses
non-fresh destinations; no live merge, accepted-head change, or canon authority
exists in this plane.

## Memory operations plane

The Studio owns a single append-only memory store. Authenticated API and CLI
operations are thin surfaces over that store, while long-running work enters
the durable AI-job plane and commits only validated unit outputs. Doctor,
audit, portable export, rebuild verification, and rollback verification are
read-only projections. A portable manifest contains digests and origin
metadata, never source bodies, absolute custody paths, or credentials. Details
and the complete surface map are in
`docs/MEMORY_OPERATIONS_API_CLI_2026-09-20.md`.

The browser's Experience projection uses an immutable import ID as its phase
boundary. Phase episodes join append-only occurrence witnesses to their exact
witness-bound representations; they do not silently substitute the latest
conversation representation. The body-free overview and virtualized episode
table expose source versus ingestion time, partial-order parent references,
memory levels, RGB receipt labels, and sideways decision/case/character-memory
references without invoking a model. See
`docs/MEMORY_EXPERIENCE_BROWSER_2026-09-20.md`.
