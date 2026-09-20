# MWP-044 — Decision-path exercise

MWP-044 is complete through disposable, deterministic fixtures. The live NAR-007 project was not used to manufacture any human decision.

The focused matrix passed 85/85 paths across branch/diff control, partial selection and reviewed materialization, the revision-acceptance gate, memory expansion, memory operations, and Experience replay/recovery. One API/CLI parity fixture required local loopback permission; it passed when rerun with that permission. The immediate preceding full repository run passed 1,038/1,038 tests, and no product code changed after that run.

Verified behaviors:

- Explicit human acceptance is the only path that appends an accepted version and moves the accepted head.
- Partial selection remains inert until reviewed materialization and a separately authorized exact acceptance.
- Rejection and rollback append forward lineage; neither rewinds or erases history.
- Stale, tampered, raced, cross-project, and out-of-scope inputs append no acceptance.
- Orphans are discovered and dispositioned explicitly without deleting their preserved source records.
- Exact retries are idempotent; interrupted work converges once; conflicting duplicates and races fail closed or produce one winner.
- Recursive compaction expands through immutable child links to exact source evidence without a model call or source mutation.
- Authenticated API and CLI share the same acceptance, replay, recovery, authorization, and closed-schema contracts.

No accepted manuscript, canon, memory truth, or live project state changed. The real-project decision gate remains human-only.

The machine-readable receipt is [report.json](./report.json).
