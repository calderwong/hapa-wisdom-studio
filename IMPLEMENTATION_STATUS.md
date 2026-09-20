# Implementation Status

## Implemented and verified

- M0: audit, ownership boundary, online backup/restore verification, and clean
  baseline regression.
- M1 first slice: content-addressed Codex JSONL import, append-only occurrences,
  coverage, query/retrieval, exact text/data evidence capsules, typed assertion
  reconciliation, candidate RGB records, recursive fan-in compaction, bounded
  orientation packets, replay, CLI, schemas, and tests.
- Real import pilot: one Hapa ecosystem conversation with 97 human/assistant
  messages was imported as 2,747 immutable occurrences and witnesses, including
  507 tool calls and 507 results; idempotent re-import, replay, and SQLite
  integrity passed. See `docs/MEMORY_IMPORT_PILOT_2026-09-19.md`.
- Earlier bounded pilot: 414 occurrences imported; exact capsule, non-live RGB
  candidate chain, two compaction levels, and one bounded packet created and
  replayed successfully.
- Import hardening: parser v3 separates logical occurrences, versioned
  representations, and per-line witnesses; the real source resolves to 2,525
  logical occurrences, 2,718 representations, and all 2,747 witnesses. See
  `docs/MEMORY_IMPORT_HARDENING_2026-09-19.md`.
- Evidence hardening: capsule v2 binds exact selectors to owner, occurrence and
  representation revisions, transformation, actor, source time, realm,
  timeline, and access scope; stale, fabricated, inaccessible, cross-realm,
  and cross-timeline requests fail with distinct codes. Claims, beliefs,
  hypotheses, unknowns, bounded absences, conflicts, and supersession are
  append-only candidate records. See
  `docs/MEMORY_EVIDENCE_RECONCILIATION_2026-09-19.md`.
- Evidence-linked generated recollection: a live Ollama candidate was compiled
  from one exact Inheritance Packet and Evidence Capsule with closed conflict,
  uncertainty, identity, model-revision, media, secret, and false-belief
  boundaries. It remains separate from truth, canon, and autobiographical fact.
  See `docs/MEMORY_GENERATED_RECOLLECTION_2026-09-20.md`.
- Ownership bridge contract: the real Second Brain, Registry, Overwatch,
  Overwind, and Studio boundaries are recorded. The Studio now has an
  append-only, hash-chained origin outbox; exact owner receipts; stable
  contiguous cursors; revocation; replay; CLI; and closed schemas. Cross-node
  delivery remains off. See `docs/MEMORY_OWNERSHIP_BRIDGES_2026-09-20.md`.
- Verification: all 962 repository tests passed after the ownership bridge was
  added; the focused memory/bridge suite passed 30/30 tests.

## Scaffolded or partial

- Red/Blue/Green roles and a generated recollection have been qualified against
  one exact live Ollama provider/model revision; broader provider and model
  qualification remains open.
- Context compilation includes exact target-tokenizer inheritance packets for
  the qualified model path; other target runtimes still need their own exact
  tokenizer proof.
- Capability metadata and CLI exist; HTTP and UI parity do not.
- Both supplied research documents are now reconciled against current source,
  the live `8800` runtime, and the disposable `8812` evaluation runtime. See
  `docs/MEMORY_WISDOM_RESEARCH_RECONCILIATION.md`.

## Blocked or deferred

- The real Second Brain owner is verified by its CLI, but its HTTP service was
  offline at discovery. Agent Registry is installed but its runtime and owner
  receipt path were offline; Avatar bindings remain unavailable.
- Cross-node transport and real owner receipts are not yet implemented or
  exercised. The local bridge ledger is contract-verified only and makes no
  delivery, Registry-identity, board-mutation, or publication claim.
- M2/M3 cross-source identity reconciliation, remaining privacy controls,
  broader live-model qualification, and creative inheritance benchmarks remain
  deferred to their board cards.

## Rollback

No live deployment occurred. Revert the implementation commit and discard the
private pilot database; the verified pre-change online backup remains available
in the ignored timestamped report directory.
