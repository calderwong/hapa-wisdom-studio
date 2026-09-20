# Recursive loss-aware memory compaction — 2026-09-20

## Implemented boundary

The Memory store now has a deterministic, append-only chronological hierarchy:

```text
exact occurrences → episode → phase → epoch → root
```

Episodes bind 2–64 exact source occurrences. Phase, epoch, and root nodes bind
2–8 nodes from the immediately lower level. Parent construction rejects stale
children, cross-realm or cross-timeline material, access-policy drift, wrong
levels, and overlapping source coverage. This prevents two summaries of the
same occurrence from being counted as independent support.

Every node contains only its concise map, evidence-linked key claims,
unresolved issues, omission descriptions, retrieval-hypothesis cross-links,
and a content-addressed coverage-manifest reference. The complete occurrence
closure is stored in a separate immutable manifest, so a root does not copy
every historical hook into its active body. Original occurrences and child
nodes are never deleted.

The hierarchy is candidate memory. It cannot mutate accepted project state,
canon, manuscript content, source records, or external systems.

## Staleness and re-compaction

`memory compact-invalidate` appends an invalidation for the selected node and
every chronological ancestor. Supported triggers are new material, changed
decisions, corrected entities, policy or model changes, drift-audit failures,
and source-revision changes. A stale root is rejected by the retrieval
evaluation rather than represented as current.

A replacement may supersede only an explicitly stale node at the same level,
realm, and timeline. Its immutable re-compaction diff records added/removed
occurrence and child IDs plus summary, omission, and unresolved-issue changes.
Unchanged sibling branches can be reused. Historical nodes and invalidations
remain replayable, and retrying an already materialized historical request is
idempotent even after that node became stale.

## Expansion and retrieval proof

`memory compact-expand` performs a read-only exact occurrence expansion within
one node's coverage, after rechecking realm, timeline, and local-private access.
It accepts either explicit occurrence IDs or a bounded literal query. It does
not provide arbitrary filesystem access.

`memory compact-evaluate` stores an exact comparison between:

- a case-insensitive literal match over the root summary and key claims; and
- the same literal match over preserved exact occurrences inside the root's
  coverage manifest.

The record reports expected occurrence recall and whether retrieval restored an
old detail absent from the root. It explicitly records
`semanticRetrievalEvaluated: false`; no vector, embedding, or broad semantic
recall claim is made by this slice.

## Bounded real-data pilot

The ignored pilot database is
`reports/memory-wisdom/2026-09-19T181302-0700/memory-97-message-compaction-v7.sqlite3`.
Its current inventory contains 99 human/assistant message occurrences and 2,525
total occurrences. This MWP-015 pilot compacted a bounded chronological subset
of 16 message occurrences into 8 episodes, 4 phases, 2 epochs, and 1 root.

The original root was invalidated from one corrected-entity episode trigger.
Exactly its episode→phase→epoch→root dependency path became stale. The path was
rebuilt append-only while reusing the unaffected epoch.

- Original root: `memory-compaction-root-dc28ecfca4d106908afebb5a`
- Current root: `memory-compaction-root-6239aba33fa32557a6332dc2`
- Current root digest: `fadb268d924f7d9b75524607981af9087f3a5d094ed8ff7cabc32c10a845066a`
- Coverage manifest: `memory-compaction-manifest-ea0143d7a1fcf9caf39d5714`
- Retrieval evaluation: `memory-compaction-retrieval-5614d3033b8e4c822d4a18b9`
- Root-only old-detail hit: false
- Root plus exact retrieval expected recall: 1.0 for one preregistered occurrence
- SQLite integrity: `ok`
- Memory replay: clean

The one-item recall result is a functional proof, not a quality benchmark. It
does not establish semantic retrieval, whole-history recall, or the prompt's
provisional 95%/98% semantic targets. Corpus-scale and held-out measurement
remain later board work.

## Public contracts

- `schemas/memory-compaction-coverage-manifest.schema.json`
- `schemas/memory-compaction-node.schema.json`
- `schemas/memory-compaction-invalidation.schema.json`
- `schemas/memory-compaction-expansion.schema.json`
- `schemas/memory-compaction-retrieval-evaluation.schema.json`

CLI operations are `memory compact`, `memory compact-show`,
`memory compact-invalidate`, `memory compact-expand`, and
`memory compact-evaluate`. HTTP/UI parity and persistent background job
scheduling are intentionally deferred to their dedicated board cards.
