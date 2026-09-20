# Implementation Status

## Implemented and verified

- M0: audit, ownership boundary, online backup/restore verification, and clean
  baseline regression.
- M1 first slice: content-addressed Codex JSONL import, append-only occurrences,
  coverage, query/retrieval, exact evidence capsules, candidate RGB records,
  recursive fan-in compaction, bounded orientation packets, replay, CLI, schemas,
  and tests.
- Real pilot: 414 occurrences imported; exact capsule, RGB candidate chain, two
  compaction levels, and one bounded packet created and replayed successfully.
- Verification: all 935 repository tests passed, followed by a successful
  160-card smoke run.

## Scaffolded or partial

- Red/Blue/Green artifact contracts exist, but the pilot is non-live and no
  model role is qualified.
- Context compilation uses exact UTF-8 byte budgets; model-specific token budget
  proof is absent.
- Capability metadata and CLI exist; HTTP and UI parity do not.
- Both supplied research documents are now reconciled against current source,
  the live `8800` runtime, and the disposable `8812` evaluation runtime. See
  `docs/MEMORY_WISDOM_RESEARCH_RECONCILIATION.md`.

## Blocked or deferred

- The configured Ollama model is absent; LM Studio has no Studio adapter;
  Registry credentials and Avatar bindings are unavailable.
- No compatible Second Brain owner was located, so no cross-node bridge exists.
- M2/M3 generated recollection, multi-source reconciliation, privacy controls,
  cross-node publication receipts, live-model qualification, and creative
  inheritance benchmarks remain deferred.

## Rollback

No live deployment occurred. Revert the implementation commit and discard the
private pilot database; the verified pre-change online backup remains available
in the ignored timestamped report directory.
