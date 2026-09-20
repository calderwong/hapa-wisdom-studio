# Memory Compaction and Context

The memory hierarchy is loss-aware: occurrences and evidence capsules are never
deleted when a summary is created. Recursive `episode`, `phase`, `epoch`, and
`root` artifacts require a fan-in of two through eight children. Every node
lists its child IDs, unresolved issues, and omission map.

Context compilation is deterministic over a selected root and ordered artifact
list. It adds complete artifacts until the configured UTF-8 byte budget would
be exceeded; the compiler omits whole artifacts with a reason rather than
silently truncating text. Token-model equivalence is deliberately not claimed:
`modelTokenBudgetVerified` remains `false`.

The pilot imported 414 occurrences, built two summary levels, and compiled a
5,563-byte stored packet under an 8,000-byte limit. Exact older detail remained
queryable from the cold occurrence archive. The packet is orientation only and
cannot mutate identity, canon, accepted prose, or project state.
