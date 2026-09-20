# Memory Protocol Extensions

This slice adds five versioned, append-only record families without changing
existing Card, Story, revision, canon, or human-decision contracts:

- `hapa.experience-occurrence.v1` stores provider-native event identity,
  ordering, realm, authority, and a redacted derived representation. Raw import
  bytes remain a content-addressed local witness.
- `hapa.evidence-capsule.v2` freezes exact Unicode-code-point quote or RFC 6901
  data selectors against a specific occurrence, representation, transformation,
  actor, source time, realm, timeline, access scope, and revision digest.
  Current-revision selection is the default; historical evidence must opt in.
- `hapa.assertion-reconciliation.v1` keeps claims, actor-bound beliefs,
  hypotheses, unknowns, and bounded absence distinct, with explicit conflict
  and supersession edges. Every result is candidate-only and cannot mutate
  accepted prose, canon, or an external system.
- `hapa.memory-artifact.v1` stores candidate RGB lenses and recursive summary
  nodes. Red and Blue must have independent execution IDs over the same input
  snapshot before Green is accepted.
- `hapa.context-packet-manifest.v1` is an orientation-only, byte-budgeted
  packet. It explicitly denies canon, accepted-head, and structured-state
  mutation authority.

All records carry stable IDs and SHA-256 record digests. SQLite triggers reject
updates and deletes. `memory replay` recomputes every stored digest. Selectors
fail closed with distinct stale, fabricated, inaccessible, cross-realm, and
cross-timeline errors. Cross-node publication, Registry acknowledgement, and
two-store atomicity are not claimed.

## Reviewed M6 protocol memory

Calder authorized Codex to proxy operational review so machine-verifiable gates
could advance. The following patterns passed that bounded review and are now
recorded as reusable protocol memory. This is not human literary acceptance,
canon judgment, Card governance approval, media-quality review, or creative-
benefit evidence.

- `m6-pattern-separate-truth-axes`: record contract availability, runnable
  integration, live execution receipt, quality evidence, and remote-owner
  acknowledgement independently. One axis never implies another.
- `m6-pattern-candidate-only-specialists`: mined Wisdom, timeline/canon review,
  and curriculum outputs remain candidates at the existing Card, temporal,
  story, and taxonomy owners. A review projection cannot promote them.
- `m6-pattern-receipt-before-remote-claim`: owner readiness, submission
  acknowledgement, partial progress, cancellation request, cancellation
  acknowledgement, and rollback are distinct append-only facts. A local plan
  or health probe is not a remote acknowledgement.
- `m6-pattern-draft-media-custody`: media handoffs require exact Scene, source,
  Card, style, identity/consent, timeline, canon-snapshot, prompt-reference, and
  parameter provenance. Received assets remain draft-only until a separate
  owner-governed promotion.

The canonical machine-readable projection is
`hapa.m6-implementation-status.v1`; it binds these reviewed patterns to the
digest-verified MWP-060 and MWP-061 artifacts.

## Event classes

The module appends body-free Studio events for import, capsule sealing, typed
assertion reconciliation, artifact append, and packet compilation in the same
transaction as its authoritative record. Raw content is not copied into the
event ledger.
