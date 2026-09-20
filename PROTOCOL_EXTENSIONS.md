# Memory Protocol Extensions

This slice adds four versioned, append-only record families without changing
existing Card, Story, revision, canon, or human-decision contracts:

- `hapa.experience-occurrence.v1` stores provider-native event identity,
  ordering, realm, authority, and a redacted derived representation. Raw import
  bytes remain a content-addressed local witness.
- `hapa.evidence-capsule.v1` freezes exact Unicode-code-point quote selectors
  against a specific representation and source revision digest.
- `hapa.memory-artifact.v1` stores candidate RGB lenses and recursive summary
  nodes. Red and Blue must have independent execution IDs over the same input
  snapshot before Green is accepted.
- `hapa.context-packet-manifest.v1` is an orientation-only, byte-budgeted
  packet. It explicitly denies canon, accepted-head, and structured-state
  mutation authority.

All records carry stable IDs and SHA-256 record digests. SQLite triggers reject
updates and deletes. `memory replay` recomputes every stored digest. Cross-node
publication, Registry acknowledgement, and two-store atomicity are not claimed.

## Event classes

The module appends body-free Studio events for import, capsule sealing, artifact
append, and packet compilation in the same transaction as its authoritative
record. Raw content is not copied into the event ledger.
