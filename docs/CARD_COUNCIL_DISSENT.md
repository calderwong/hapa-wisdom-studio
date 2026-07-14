# Card Council dissent synthesis

A sealed Card Advocate Council can disagree for several different reasons.
Wisdom Studio preserves those differences instead of averaging Card scores or
inventing a single compromise recommendation.

The deterministic synthesizer compares every pair of sealed Card protocol
records and keeps five classifications separate:

- `scope`: the actions address different stable targets;
- `goal`: the Card or result success criteria differ;
- `evidence`: the exact evidence, counterevidence, or requested evidence kinds differ;
- `mechanism`: the diagnosis, score anchor, comparison, or bounded action differs;
- `true-tradeoff`: at least one sealed Card run explicitly marks a guardrail risk.

Every classified disagreement retains the two Card/run/revision digests and the
exact differing fields. The synthesis never averages scores and never chooses a
preferred action. Provider-written diagnosis and action text remains a
provider hypothesis, even though the structural comparison is deterministic.
Synthetic test Councils remain labeled `synthetic-test-structure`; they are
never relabeled as provider participation evidence.

## Discriminating experiments

Non-value disagreements receive the cheapest structurally appropriate proposed
experiment: inspect stable scope, collect one discriminating exact quote, test
the success criterion, or compare the smallest reversible variants through an
audience-matched blind test. These are proposals only and cannot write prose,
canon, or the accepted manuscript head.

An explicit guardrail risk is a value conflict, not a score-arithmetic problem.
Every such `true-tradeoff` routes to `human:creative-director` with the at-risk
guardrail and a request to choose the governing protected value, defer, or ask
for one narrower experiment. More evidence can inform that choice but cannot
make it for the author.

## Analysis integration and atomicity

Every completed verified-provider Council is synthesized and revalidated before
the analysis engine opens its existing persistence transaction. The synthesis is
embedded in the immutable run output; its ID, record digest, Council binding,
unresolved count, true-tradeoff count, Creative Director queue count, and
no-preference flag are copied into the completion event lineage.

The revision transaction does not silently elevate the `primary` seat. It keeps
every sealed Card action and record digest as a co-equal candidate, marks every
predicted Card delta unresolved, forbids primary-action preference, and proposes
no generated text. Only the synthesis's bounded experiments or its explicit
`human:creative-director` route may move the inquiry forward. They still cannot
apply prose or accept a revision.

Synthesis validation and exact run/Council/project/unit/seal binding happen
before any analysis write. A synthesis exception, malformed result, or binding
mismatch therefore leaves no Analysis Run, Card Run, Experience, Revision
Transaction, Proposal, Opportunity, or completion event. A failed, partial,
timed-out, or cancelled Council never calls the synthesizer at all.

## Integrity

Only a completed, fully sealed peer-blind Council can be synthesized. Failed,
timed-out, cancelled, or partial Councils fail closed. Syntheses are idempotent
per Council record digest, append-only, replayable, and contain no acceptance
authority.

Contracts:

- `schemas/card-council-dissent-synthesis.schema.json`
- `schemas/card-council-dissent-replay.schema.json`

Implementation and tests:

- `hapa_wisdom_studio/dissent_synthesis.py`
- `tests/test_dissent_synthesis.py`
- `tests/test_dissent_analysis_integration.py`
