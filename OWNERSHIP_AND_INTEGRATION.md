# Ownership and Integration

Status: implementation boundary for the 2026-09-19 memory/wisdom slice.

The Hapa Protocol Standards were re-read on 2026-09-19. The verified repository
root is `$HAPA_DESKTOP_ROOT/hapa-wisdom-studio`; implementation is being
performed in an isolated Git worktree on branch
`codex/memory-wisdom-v2-20260919`.

## Authoritative writers

| Object | Authoritative writer | Integration rule |
| --- | --- | --- |
| Provider export bytes and imported occurrences | The provider/export owner; this module stores a content-addressed witness and normalized occurrence | Imports append; a repeated native event becomes another witness, not another occurrence |
| Manuscripts, Story Objects, Card runs, revisions, accepted heads, and human decisions | Hapa Wisdom Studio's existing stores and public contracts | Memory records only opaque IDs, revisions, and digests; it never writes owner tables |
| Original Wisdom catalog | The pinned external 160-row CSV | Read-only import; the integration never rewrites or extends the CSV |
| Memory occurrences, evidence capsules, RGB candidate artifacts, summary nodes, and packet manifests | The new Wisdom Studio memory module | Append-only records in the Studio database; accepted project/canon/policy state is never implied |
| Agent identity | Hapa Agent Registry | Identity, character instance, model revision, and execution are separate fields; local IDs remain explicitly non-Registry until an exact owner result is recorded |
| Accepted fictional canon | Existing project/timeline canon authority | Memory and generated recollection remain candidate/proposal records |
| Search projections | The memory module as rebuildable projections over its records | Rebuild may replace indexes only; it cannot delete occurrences or owner data |
| Private raw text, full evidence, source lineage, and source-derived views | Hapa Second Brain | Studio bridge payloads contain portable references only and never write the owner database directly |
| Tasks, Kanban cards, dependencies, and board events | Hapa Overwatch Kanban | A Studio evidence reference cannot itself move a card or rewrite board history |
| Acknowledged Hapa subscriber history | The authorized Hapa Node/Overwind route | Redis and Elasticsearch are rebuildable projections; publication is acknowledged only by an exact durable receiver receipt |

## Transaction and bridge boundary

Memory appends and their body-free Studio event are committed in one SQLite
transaction. The implemented bridge contract provides a hash-chained origin
outbox, exact idempotency keys, receiver receipts, append-only revocations,
stable contiguous acknowledgement cursors, and deterministic replay. Cross-node
transport remains deliberately unimplemented: enqueue, remote delivery,
receiver commit, and local receipt are separate transactions, and no two-store
atomic write is claimed. A local outbox row has
`externalMutationPerformed: false`; only an exact receiver receipt may advance
the derived acknowledgement cursor.

The current discovery record is explicit rather than optimistic. Second Brain
was found and verified healthy through its owner CLI, while its HTTP service was
offline. Agent Registry was installed but its runtime was offline. Overwatch's
owner CLI and append route were verified. The Node Map's Second Brain entry had
an unresolved environment path despite the real owner being present. These
observations do not authorize Studio to write another owner's store.

See `docs/MEMORY_OWNERSHIP_BRIDGES_2026-09-20.md` and the closed
`memory-bridge-*` schemas for the exact contract.

## Authority boundary

Imported text and model output are untrusted data. RGB artifacts are independent
candidate interpretations over one frozen occurrence snapshot. Green may
propose state changes but cannot accept prose, canon, identity, project policy,
or human decisions. Generated recollection cannot back-write structured state.

The module may resolve exact evidence and compile bounded packets. It may not
mint human identity, Registry participation, provider readiness, cryptographic
assurance, or literary efficacy.
