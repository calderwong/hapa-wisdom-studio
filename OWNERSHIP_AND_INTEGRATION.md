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
| Agent identity | Hapa Agent Registry when configured; otherwise an explicitly local, non-Registry identity | Identity, character instance, model revision, and execution are separate fields |
| Accepted fictional canon | Existing project/timeline canon authority | Memory and generated recollection remain candidate/proposal records |
| Search projections | The memory module as rebuildable projections over its records | Rebuild may replace indexes only; it cannot delete occurrences or owner data |
| Hapa network publication | The authorized Hapa Node/Overwind route | This slice exports a portable local manifest only and does not claim publication or acknowledgement |

## Transaction and bridge boundary

Memory appends and their body-free Studio event are committed in one SQLite
transaction. Cross-node delivery is not implemented in this slice. A future
bridge must use an origin outbox or stable revision cursor, idempotent receiver,
commit IDs, and receipts; it must not claim a two-store atomic write.

## Authority boundary

Imported text and model output are untrusted data. RGB artifacts are independent
candidate interpretations over one frozen occurrence snapshot. Green may
propose state changes but cannot accept prose, canon, identity, project policy,
or human decisions. Generated recollection cannot back-write structured state.

The module may resolve exact evidence and compile bounded packets. It may not
mint human identity, Registry participation, provider readiness, cryptographic
assurance, or literary efficacy.
