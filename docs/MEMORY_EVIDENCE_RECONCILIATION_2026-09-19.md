# Memory Evidence and Reconciliation Verification

Date: 2026-09-19 (America/Los_Angeles)

## Scope

This receipt covers `MWP-012`, exact Evidence Capsules and typed assertion
reconciliation. Hapa Wisdom Studio remains the origin writer for these internal
candidate records. The pass did not write to Hapa Lore, Second Brain, accepted
manuscript state, accepted canon, or any external subscriber.

## Contract delivered

- `hapa.evidence-capsule.v2` supports exact Unicode text selectors and exact
  RFC 6901 data selectors.
- Every sealed selector binds the Hapa owner, native object, immutable
  occurrence, occurrence revision, representation revision, transformation
  version, sealing actor, source time, realm, timeline, and access scope.
- The latest witnessed representation is selected by default. A historical
  representation requires `revisionMode=historical`.
- Explicit fail-closed codes cover stale revision or projection,
  fabricated/mismatched text or data, inaccessible scope, cross-realm evidence,
  and cross-timeline evidence.
- `hapa.assertion-reconciliation.v1` stores claim, actor-bound belief,
  hypothesis, unknown, and bounded absence as different kinds. Conflict and
  supersession remain explicit directed relations rather than overwrites.
- Absence requires a named corpus/query/coverage statement and
  `universalClaim=false`. Unknown does not impersonate absence.
- All reconciliations are `candidate-not-canon`. Their authority object denies
  accepted canon mutation, accepted manuscript mutation, and external
  publication.

## Verification

The focused memory suite passed ten tests. It covers current and explicit
historical revisions, exact text and data selectors, all five rejection
boundaries, every epistemic kind, conflict and supersession, idempotent retry,
append-only triggers, CLI create/read parity, schema registration, and replay.
The final exact-state repository suite passed all 940 tests in 261.621 seconds when run with
local loopback binding enabled. A first sandboxed run produced 149 bind-denied
errors and no assertion failures; the unrestricted repeat removed every error.

A private ignored database copied from the 97-message real Hapa conversation
pilot was migrated in place for a body-minimal verification. No private body is
reproduced in this committed receipt.

| Check | Result |
| --- | --- |
| Raw source digest | `0cde60c47ddf83fe7c3b250a28f0cec7f568664f90398e1bedb70f2068739fbf` |
| Logical occurrences | 2,525 |
| Versioned representations | 2,718 |
| Immutable source witnesses | 2,747 |
| Capsule v2 records appended | 1 |
| Typed reconciliation records appended | 1 |
| Assertion kinds exercised | claim, belief, hypothesis, unknown, absence |
| Relation kinds exercised | conflicts, supersedes |
| Body-free ledger events appended | 2 |
| Memory replay | clean, zero failures |
| SQLite integrity check | `ok` |

The capsule ID is `evidence-capsule-abe74003f5c84616c07cc68e`; the
reconciliation ID is `assertion-reconciliation-9521bb4a100aa47c8ad3db09`.
These IDs and digests identify private local records but do not expose their
source body.

## Limits and next gate

This pass proves deterministic validation and storage, not model truth or
semantic quality. Red, Blue, and Green live role qualification remains the next
board gate (`MWP-013`). Cross-node publication and subscriber acknowledgement
remain later work and must carry separate receipts.
