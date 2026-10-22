# WFL-001 — contract reuse and integration-gap audit

Status: historical audit complete; current live readiness not rechecked
Observed source head: `be1a7acea7f916d483099465467efdef2d4c00aa`
Audit time: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC

## Historical evidence scope — Git review 2026-10-22

All service, model, profile, canary, readiness and gate observations below are
reports from the September audit time above, including prose using “current”
or “live.” They were not re-probed by this review. The report is a reuse/design
record, not fresh health, model qualification, unattended-run authority or a
new completion decision. Earlier mapping/implementation claims remain bounded
to their cited sources and original evidence.

This Git review checks source/schema existence and byte bindings to the reported
source commit, complete unique WFL mapping, portable paths and preserved
authority boundaries. The machine report's `reviewScope` separates that narrow
check from its unchanged historical `liveRuntime` observation. Original drafts
are preserved privately. Source references and tests do not certify present
runtime behavior, semantic quality or the entire implementation.

## Decision

Build the efficacy flywheel as versioned extensions over the Studio's existing
provider, job, context, Card, variant, blind-review, acceptance, Experience,
and recovery contracts. Do not create a second incompatible writing stack and
do not widen the legacy Avatar Council beyond its one-to-three-seat contract.

The current target is oMLX/Qwen 3.8, not Ollama/Qwen 3.5. The live primary
Studio on port 8812 is configured for `omlx-local/qwen38-flash-next`, and the
oMLX service on port 8000 is healthy. Its current provider canary has expired,
however, so it is reachable and compatible but not currently verified. Studio
has zero Hermes bindings and no live blind-evaluation session. Those are
specific downstream gates, not an undefined blocker.

The planned `127.0.0.1:8001/v1` / `qwen38-flash-next:fast` binding is not live:
port 8001 does not answer and the primary oMLX inventory does not advertise a
`:fast` alias. WFL-002 must either create and qualify that isolated alias or pin
a different concrete current alias. It must preserve the user's existing
`conviction` profile and primary port-8000 service.

## Installed release, source, and runtime truth

| Subject | Observed state | Authority / limitation |
| --- | --- | --- |
| Audit checkout | Branch `codex/memory-wisdom-v2-20260919`, HEAD `be1a7acea7f916d483099465467efdef2d4c00aa` at audit start | Exact Git source observation. Later audit commits necessarily advance HEAD. |
| Desktop checkout | `d95c4e7bc9cbc82caec074fc85e4b67610dd4d85` | Separate main worktree; it was not modified. |
| Primary Studio | `http://127.0.0.1:8812`, package `0.1.0`, process started 2026-09-20 15:59:51 PDT from the audit checkout | Live health proves service state, not exact loaded commit. `/health` does not expose a build revision and the worktree advanced after process start. |
| Primary Studio provider | oMLX / `qwen38-flash-next`, reachable and compatible, verification expired | Live health state `degraded`; every capability canary is false until refreshed. Historical qualification does not override this state. |
| Primary oMLX | `http://127.0.0.1:8000/v1`, oMLX `0.7.0.dev2`, source `b390b31e0c6831225fed0f24d278eb1db7fcb68b` | Live health is healthy with one loaded model. Runtime endpoint identifies the alias but does not expose the configured artifact revision cryptographically. |
| Primary model | `Jundot/Qwen3.8-Flash-Next-oQ4e-mtp`, alias `qwen38-flash-next`, configured revision `2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8` | Configuration/report identity; live endpoint advertises base plus `interactive`, `coding`, `quality`, and `long-context` aliases. |
| Planned isolated oMLX | `http://127.0.0.1:8001/v1` | Not running. No `qwen38-flash-next:fast` alias is advertised on the primary service. |
| Hermes | Agent `0.21.0` (`2026.8.31`, upstream `afc3b7c6`) | The existing `conviction` profile is stopped and points to port 8000 / `qwen38-flash-next:coding`. No dedicated experiment profile exists. |
| Studio↔Hermes | Zero bindings and zero ready bindings | Live Studio fact. Configuration cannot be called participation. |
| Ollama comparison | Ollama `0.34.2`; only the MeroMero 25.2B Q4 artifact is installed | `qwen3.5:27b` is absent and is not the flywheel target. |
| LM Studio comparison | Reachable with Qwen 3.8, Gemma 4, and creative Qwen 3.8 artifacts | Inventory only; qualification is not transitive. |

The WIS-059 evaluation instance on port 8831 uses a disposable `/tmp` database
and was launched without the explicit oMLX provider configuration. Its missing
Ollama `qwen3.5:27b` default is a legacy configuration trap, not the primary
runtime choice. WFL-002 must make the intended provider binding explicit so an
isolated launch cannot silently regress to that default.

## Existing contracts to retain

### Council cap

`AvatarCouncilStore._definition` enforces one to three ordered executor jobs,
with primary, companion, then sentinel Card roles. Cards, Registry actors,
profiles, and jobs must be distinct. Semantic routing and ordinary Card
transactions separately enforce zero-to-three or one-to-three Card choices.

That cap is a correct interaction/safety boundary for the existing Council. It
is not the arbitrary-N experimental context requested by WFL-005. The new
experiment context-hand contract will reference exact Card revisions and token
budgets while leaving Council schemas and behavior intact.

### Blind review

The append-only blind store already supports randomized anonymous A/B samples,
four required roles (Primary, Companion, Sentinel, Holistic), exact evidence,
tie, abstain, immutable ballots, delayed mapping reveal, and a seal with no
acceptance authority. Its core has a trusted provider-participant verifier, but
the shipped standard UI/API/CLI intentionally allows human readers only; typed
provider IDs cannot prove execution.

WFL-012 should extend this model for experiment-general human ballots,
protected-style regression annotations, separately stored model ballots, and
attributable adjudication. It must not rewrite the existing ballots or turn a
preference, seal, operational proxy decision, or experiment completion into
creative acceptance.

### Four-call paired measurement

`PairedCardMeasurementExecutor` already performs the acceptance-specific four
independent provider invocations:

1. Primary Card on baseline;
2. Primary Card on candidate;
3. Sentinel Card on baseline; and
4. Sentinel Card on candidate.

Each run binds exact source, current Card revision, v0.2 output contract,
provider/model/adapter verification, and proposal-only authority. The executor
rechecks provider verification, accepted head, inert candidate, and Card
revisions after the fourth call. This is reusable evidence for a bounded pair,
not a general no-card/A/B/A+B experiment runner, human result, Avatar
participation, or conditional rating.

### Jobs, contexts, variants, Experience, and recovery

- Durable AI jobs already provide attempts, events, checkpoints, leases,
  heartbeats, cancellation requests, idempotency, replay, and recovery.
- Context Packet, Mode, and Card protocol contracts already bind exact source,
  selected Card revisions, bounded outputs, and no-silent-apply authority.
- BranchDiff, Patch Preview, Writer Generation, and Rewrite Variant stores
  already provide inert candidates, immutable roots/parents, exact spans,
  stale-head checks, and compensating rollback.
- Card Experience, governance cases, and policy-memory candidates already keep
  append-only positive/negative evidence, corrections, replay, and separate
  promotion authority.
- Backup, bundle, and desktop lifecycle contracts already supply snapshot,
  health-gated launch, export, and rollback primitives.

These are the integration seams. WFL-004/005/006/012/015/017 add small closed
extension domains; they do not duplicate the source ledgers.

## Full WFL reuse map

| Card | Reuse now | Required delta / honest gate |
| --- | --- | --- |
| WFL-000 | Existing quality reports and protected gates | Planning scope only; no unattended execution authority. |
| WFL-001 | All contracts in this audit | Mapping closes here; implementation and live readiness remain downstream. |
| WFL-002 | Provider qualification + Hermes Avatar executor | Resolve absent 8001/`:fast`; create isolated deny-by-default profile and live binding without modifying `conviction`. |
| WFL-003 | Provider canaries + Card protocol + Writer variants | Run current Hermes evaluation/enhancement canaries and offline/drift/malformed/expiry failures. |
| WFL-004 | AI jobs + artifact/variant lineage + recovery | Add campaign/attempt/replicate/treatment/root/parent/evaluator events and private-artifact policy. |
| WFL-005 | Context Packet + Card protocol + legacy Council | Add ordered arbitrary-N context hands, exact token budget, zero-card control, and overflow rejection; preserve Council cap. |
| WFL-006 | Branch lineage + durable jobs | Add matched arms, fresh-session replicates, order randomization, seed availability, and contamination records. |
| WFL-007 | Card protocol + Writer/continuity/variant contracts | Add critique/intended-gain/preservation envelope and control-arm validation. |
| WFL-008 | Hermes + contexts + variants + blind review | Requires a real bounded run and genuine human comparison; no-effect/negative remains valid. |
| WFL-009 | Novel benchmark + quality reports + bundles | Add consent/rights, split registry, duplicate detection, negative controls, and held-out secrecy. |
| WFL-010 | Quality scales + blind dimensions + Reader Effects | Version the approved rubrics, protected floors, worthwhile gain, regression, applicability, and dissent rules. |
| WFL-011 | Blind store + Hermes executor | Add isolated reviewer-agent packets, sealed first-round model ballots, and correlation disclosures. |
| WFL-012 | Blind store/surface | Generalize human experiment ballots/adjudication while preserving tie, abstain, dissent, delayed reveal, and separate acceptance. |
| WFL-013 | Reader-profile governance + creative admission | Add calibration epochs, agreement/bias/adversarial tests, exclusions, and drift status. |
| WFL-014 | Creative ablation + variant cohorts | Add matched marginal contribution/interaction estimation with uncertainty and confounders. |
| WFL-015 | Blind evidence + quality vectors | No conditional tie-aware rating model exists; implement comparable-cohort ratings without confusing 0/2/4 Card anchors. |
| WFL-016 | Experience/replay/recovery | Add deterministic rating projection, eligibility snapshot, supersession, duplicate protection, and property tests. |
| WFL-017 | Durable jobs + provider queue facts | Add finite campaign budgets, local concurrency one, shared inference lock, interactive priority, circuit breakers, and authorization. |
| WFL-018 | Blind/Experience/quality evidence + shared run status | Build the accessible Experiment Lab over exact lineage and provisional utility. |
| WFL-019 | Experience + Card governance + policy candidates | Link only sealed eligible evidence into candidate changes; require held-out evaluation and human promotion. |
| WFL-020 | Benchmark + jobs + recovery | Run a predeclared held-out pilot; current engineering/proxy reports are not statistical certification. |
| WFL-021 | Context/Mode/Writer + future utility | Add uncertainty-aware Card selection and ad-hoc latency budgets after validation. |
| WFL-022 | Context + Hermes binding + style/quality evidence | Define portable writing configuration separate from identity, secrets, tools, biography, and memory. |
| WFL-023 | Creative admission + blind evaluation | Requires three distinct profiles and genuine held-out recognizability, diversity, quality, and fidelity evidence. |
| WFL-024 | Hermes profiles + backup/release | Add reviewed export mapping, effective-config proof, scoped backup/rollback, and drift revalidation. |
| WFL-025 | Jobs + backup + parity/release surfaces | Run integrated UI/API/CLI, privacy, injection, accessibility, cleanup, and recovery proof. |

The machine audit covers all 26 WFL cards and checks its acceptance count
against `board-plan.json`; a missing or duplicated WFL mapping fails the test.

## Additive migration design

The minimal planned extensions are:

1. experiment/treatment/run lineage;
2. ordered Card context hand plus token budget;
3. experiment arms and replicates;
4. human and model judgment events;
5. rating projections with supersession; and
6. finite campaign policy and budgets.

Each extension will use closed versioned schemas, reference existing immutable
IDs/digests, and register its tables/capabilities in backup, replay,
corruption, privacy, and parity tests. Legacy and new readers coexist. Only
explicit bounded-run entry points write the new versions. Any backfill is a
derived projection; it does not rewrite a source event, result, ballot, variant,
accepted head, or Experience record.

## Rollback design

Rollback stops new flywheel writers and disables their entry points by
capability/readiness flag. Existing manual writing, Council, Mode, and blind
review paths remain readable and independently usable. Completed attempts,
ballots, outputs, and ratings remain append-only. Derived mistakes are
superseded or compensated; they are not deleted.

Provider/profile work requires a scoped backup, an effective-config check after
change, and an effective-config check after restore. A local cancellation is
not a confirmed remote stop. WFL-001 changed no service, provider config,
Hermes profile, model inventory, project database, accepted head, canon, or
external state.

## Gates and owners reported at audit time

There is no amorphous blocker. The current gates are:

- WFL-002: exact running build/artifact identity is not exposed; port 8001 and
  `:fast` are absent; no dedicated experiment profile or Studio binding exists.
- WFL-003: the port-8812 provider verification and every capability-specific
  canary are expired.
- WFL-004/005: no unified experiment lineage or arbitrary-N budgeted context
  hand exists.
- WFL-008/012: the live Studio contains no blind session and no genuine human
  literary judgment.
- WFL-015/020: no calibrated rating flywheel or held-out statistical
  certification exists.

Historical oMLX, creative-model, RGB, Card, narrator, and engineering test
receipts remain useful evidence but do not override these current states.

## Review surface and evidence classes

This card is a read-only architecture/runtime review, so its appropriate
UI_SPEC surface is this versioned report plus the machine-readable audit. It
uses explicit `observed-live`, `implemented-tested`, `historical-live`,
`degraded`, `not-live-bound`, `not-implemented`, and `not-measured` states.
Every live fact names its endpoint or source contract; every gap names a
successor owner; migration and rollback are visible in the same review.

No production UI was changed. Genuine literary quality, human calibration,
and canon approval remain unmeasured. Machine-readable audit:
`wfl001-contract-reuse-audit.json`.
