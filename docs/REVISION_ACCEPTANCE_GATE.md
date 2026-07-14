# Net Revision Value and the human acceptance gate

Wisdom Studio now has an isolated, append-only Net Revision Value domain
for deciding whether an exact bounded candidate revision should be recommended
for acceptance. It consumes
sealed evidence, computes a deterministic Net Revision Value recommendation,
and records a separate human disposition. It never applies prose, moves the
accepted head, changes canon or the project constitution, resolves continuity
tickets, changes Card Experience, or activates acceptance policy.

The contract implements the blind-evaluation and Net Revision Value model in
`boba-tea-strum-set/hapa_continuous_improvement_framework.md`, especially its
requirements that the Primary outcome improve, audience response be matched to
the intended reader, Sentinel regressions remain bounded, continuity and project
invariants survive, confidence meet the change-scale threshold, and human gate
overrides become durable learning evidence. Version 2 also runs the framework's
separate paired Primary and Sentinel Card measurement against the exact
immutable baseline and inert candidate. The Card result is hard-gated and
scored, while the final disposition remains explicitly human.

## Exact inputs

An evaluation request closes and digest-binds all of these inputs:

- one replay-clean, immutable root BranchDiff whose baseline is still the
  current accepted head and whose target is an inert, unaccepted candidate;
  every changed span must fall inside both blind comparison ranges;
- one sealed, replay-clean blind comparison with the four required attributed
  reader roles: Primary, Companion, Sentinel, and Holistic; participant type
  and trusted execution provenance remain governed by the upstream blind store;
- the exact baseline and candidate manuscript IDs, content digests, bounded
  offsets, excerpt digests, and immutable version metadata;
- a governed reader-profile revision, its exact blind-profile revision, and a
  human grant for the `blind-evaluation` purpose at the decision tail used;
- an explicitly declared complete continuity review of the exact blind
  candidate scope; omitted coverage never defaults to complete;
- the entire canonical project-constitution JSON, its flattened constraint
  set, a human final-authority identity, and one explicit human check per
  constraint; omitted statuses never default to pass and every check is made by
  the exact final-authority identity;
- one required candidate-capable paired Card measurement: four independent
  provider invocations covering baseline and candidate for one explicit Primary
  Card and one distinct explicit Sentinel Card. Every run binds the exact
  current Card revision, the full validated v0.2 output contract, the bounded
  blind source digest and offsets, exact sealed evidence, concrete provider,
  adapter, and model versions, and the still-current canary verification;
- zero or more exact sealed Card protocol runs for the baseline or candidate.

Existing continuity projections normally describe the accepted manuscript
head. A current inert candidate is therefore covered by an explicit human
candidate-scope review. The latter is an attestation, not a claim that the
continuity engine ran and not canon. Human findings retain
`human-scoped-...-not-canon` truth status. The engine-backed hook accepts only a
future candidate-capable engine revision with an exact binding. Historical
replay verifies immutable model and ticket identity without replacing captured
ticket state with a later review tail.

The candidate-capable coordinator accepts the inert candidate as an immutable
evaluation source without pretending it is the accepted head. It performs no
Studio write. Each provider sees one bounded source at a time and must return
the ordinary closed `hapa.card-protocol-run.v1` result. Trusted code resolves
and verifies all evidence offsets and digests. After the fourth invocation the
coordinator rechecks provider verification, both current Card revisions and
output contracts, the accepted baseline, and the candidate's unaccepted state.
The append path repeats those mutable-state checks under its transaction.

The exact Card output contracts—not an acceptance-specific substitute—supply
the policy: the Primary must gain at least one quality band, hold an existing
quality-4 band, or reduce priority by at least 20 points; the Sentinel may not
regress by more than 0.5; confidence must be at least 0.65 normally or 0.75 for
macro changes; candidate guardrails must pass; and preserve evidence must name
a declared constitution invariant. A Primary miss produces an explicit
prioritized repair containing the bounded action, priority, and success test.

Optional older Card records remain advisory lineage and are excluded from the
score. Only the required paired measurement enters the hard gates and NRV. All
four participants are truthfully recorded as `provider-model` with
`avatarParticipation: not-invoked`.

## Deterministic score

The versioned operational formula is:

```text
quality contribution = 0.35 × (0.40 × Companion delta + 0.60 × Holistic delta)
reader gain          = 0.65 × Primary delta
Primary Card gain    = 0.20 × normalized Primary Card score delta
Card priority gain   = 0.05 × Primary priority-point reduction
NRV                  = quality contribution + reader gain + Primary Card gain
                       + Card priority gain
                       − Sentinel regression penalty
                       − excess Sentinel Card regression penalty
                       − unresolved continuity penalty
                       − failed-constitution penalty
                       − deterministic text-change cost
```

Role deltas are the mean change across goal fit, clarity, engagement,
continuity, and voice preservation, normalized to a 100-point range. Critical,
high, medium, and low unresolved continuity findings cost 25, 15, 5, and 2
points respectively. Each failed or unknown constitution check costs 10 points,
capped at 50. Text-change cost uses a versioned `SequenceMatcher` measurement,
capped at 25. The final score is clamped to -100..100.

Confidence combines 80% weighted reader-role confidence (`Primary .40`,
`Companion .20`, `Sentinel .20`, `Holistic .20`) with 10% Primary Card pair
confidence and 10% Sentinel Card pair confidence. Uncertainty is `1 −
confidence`; the reported interval is the score plus or minus `uncertainty ×
25`. Normal changes require
at least .65 confidence and macro changes require .75. All floats are rounded
to six decimal places and replay recomputes every component.

## Eight hard gates and six outcomes

Every recommendation carries these hard gates:

1. `primary-reader-outcome`: the attributed Primary result prefers the candidate
   and its five-dimension mean is higher than the baseline;
2. `primary-card-improvement`: the exact paired Primary Card meets its output
   contract through a quality-band gain, held quality-4 band, or qualifying
   priority reduction, with sufficient evidence, guardrails, and preserve
   binding;
3. `audience-matched-preference`: at least two roles prefer the candidate and
   candidate votes exceed baseline votes;
4. `sentinel-regression`: the Sentinel reader does not prefer baseline, and its
   continuity and voice-preservation deltas are each at least -0.5;
5. `sentinel-card-regression`: the exact paired Sentinel Card remains within the
   output contract's 0.5 regression tolerance and passes confidence,
   guardrail, and preserve checks;
6. `continuity`: candidate-scope coverage is complete and no unresolved
   critical or high finding remains;
7. `project-constitution`: every exact snapshot constraint passes under an
   explicit human final authority;
8. `evidence-confidence`: weighted reader confidence meets the change-scale
   threshold.

An accept recommendation is possible only when all hard gates pass and the
uncertainty lower bound is positive. A positive utility score can never conceal
a failed Primary reader or Primary Card outcome. It applies only to the exact
changed spans contained
in the bounded blind candidate scope and never claims whole-version acceptance.
The deterministic recommendation maps to one of the
framework's six dispositions: `accept`, `accept-with-follow-up`,
`partial-merge`, `revise-experiment`, `reject-and-roll-back`, or
`escalate-scope`.

`computedRecommendationIsAcceptance` is always false. The recommendation has
no merge, prose, or head authority.

## Human decisions and override memory

A separate request by the exact human final authority records `accept`,
`reject`, `defer`, or `override`. A normal decision must exactly match the computed action and
six-outcome disposition. Any divergence is an explicit override. An accepting
override must name every failed hard gate it bypasses. Overrides may name only
gates that actually failed; a passing gate cannot manufacture policy memory.

Every override atomically appends the full rationale and its digest to a
project-wide Team Policy Memory candidate chain. The candidate records the
exact evaluation, versions, blind session, reader-profile revision, change
scale, paired measurement, Primary and Sentinel Card revisions, output-contract
and comparison digests, computed result, human result, and overridden gates. It remains
`human-decision-not-general-policy` and `candidate-unreviewed`; a separate human
policy-review workflow must promote it. No threshold, weight, route, or active
policy changes automatically.

Both decision and policy-memory chains use exact parent ID plus parent digest.
Stale writers fail rather than overwriting another human decision.

## Replay, recovery, and append-only storage

Evaluation, decision, and policy-memory rows reject update and delete. Duplicate
idempotency keys replay the identical request; reuse with different input fails.
Replay revalidates the root BranchDiff, inert candidate, changed-span
containment, upstream blind evidence, immutable versions, historical reader-use
proof, candidate continuity bindings, the paired Card sources, four sealed
protocol runs, exact historical Card revisions and output contracts, optional
legacy Card records, every record
digest, and both parent chains before recomputing the score and recommendation.
A later reader-use revocation or continuity ticket review does not rewrite
history: replay checks the exact grant, decision tail, and captured immutable
continuity identities that existed at evaluation time. Historical replay does
not require the old provider canary still to be current; append did require and
capture that current verification, while replay verifies the immutable
verification window and sealed run provenance.

Project recovery replays every evaluation and verifies the project-wide policy
memory chain. Replay and recovery are read-only and report zero ledger, story,
head, canon, or policy mutations.

## Integration hooks

The isolated implementation is split between
`hapa_wisdom_studio/paired_card_measurement.py` and
`hapa_wisdom_studio/revision_acceptance_gate.py`. Its public hooks are:

- `PairedCardMeasurementExecutor.execute(...)` and `verify_current(...)`
- `validate_paired_card_measurement(...)` and
  `verify_paired_card_measurement_history(...)`

- `RevisionAcceptanceGateStore.constitution_snapshot(...)`
- `build_constitution_checks(...)`
- `build_human_continuity_review(...)`
- `build_engine_continuity_review(...)`
- `prepare_evaluation_request(...)`, which requires the exact root BranchDiff ID
  plus explicit, distinct Primary and Sentinel Card IDs and fails closed when a
  candidate-capable executor or current provider verification is unavailable
- `append_evaluation(...)`, `get_evaluation(...)`, and `list_evaluations(...)`
- `append_decision(...)`, `list_decisions(...)`, and `list_policy_memory(...)`
- `replay(...)` and `recover(...)`
- `build_decision_request(...)` plus the sealed continuity helpers and public
  validators for trusted callers.

These hooks are ready for a later UI/API/CLI integration task. That surface must
preserve the same closed request schemas and must not treat an accept decision
as permission to move the manuscript head without a distinct, authorized merge
workflow.

## Closed schemas and verification

The Draft 2020-12 contracts are:

- `schemas/net-revision-value-common.schema.json`
- `schemas/paired-card-measurement.schema.json`
- `schemas/net-revision-value-evaluation-request.schema.json`
- `schemas/net-revision-value-evaluation.schema.json`
- `schemas/net-revision-value-decision-request.schema.json`
- `schemas/net-revision-value-decision.schema.json`
- `schemas/net-revision-value-policy-memory-candidate.schema.json`
- `schemas/net-revision-value-replay.schema.json`
- `schemas/net-revision-value-recovery.schema.json`

Every object rejects unknown fields. Focused coverage in
`tests/test_revision_acceptance_gate.py` proves accepting and failing gates,
Primary reader and Primary Card dominance, output-contract thresholds,
prioritized repair, Sentinel reader and Card regression,
Sentinel/continuity/constitution failures, unsealed
and stale evidence rejection, inert-candidate and accepted-head enforcement,
changed-span containment, explicit (never default-pass) attestations, no
fabricated provider or Avatar participation, candidate-capable executor and
current-verification failure, exact evidence tamper rejection,
final-authority-only decisions,
failed-gate-only override scope, exact rationale memory, idempotency, optimistic
parent concurrency, append-only triggers for all three ledgers, historical
replay after grant revocation, recovery, dependency-free real-instance schema
validation, schema closure, and no story mutation.
