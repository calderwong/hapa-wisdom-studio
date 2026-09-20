# Ownership and Integration

Status: release-reconciled on 2026-09-20. Hapa Wisdom Studio is the origin
owner for its append-only memory, specialist-proposal, and media-handoff
records. It does not become the owner of imported sources, identity, canon,
accepted prose, Cards, board history, or generated-media promotion.

## Authoritative writers

| Object | Authoritative writer | Studio integration rule |
| --- | --- | --- |
| Provider-native export bytes | Provider/export owner | Store a content-addressed restricted witness; normalize append-only occurrences without claiming full-account coverage. |
| Manuscript, Story Objects, revisions, accepted head | Existing Wisdom Studio project stores | Memory and specialist layers cite exact IDs/digests and cannot move the head. |
| Wisdom Card catalog and revisions | Pinned external 160-row catalog plus Card governance | Read exact revisions; proposals never rewrite the CSV or promote a Card. |
| Memory occurrences, evidence, RGB, state, compaction, packets, recollections | Wisdom Studio memory store | Append-only candidate/evidence custody with deterministic replay. |
| Agent identity | Hapa Agent Registry | Identity, character instance, model revision, and execution remain separate; local strings are not Registry acknowledgement. |
| Timeline and accepted canon | Temporal/project owner | Specialist review is candidate-only and cannot promote canon. |
| Tasks and Kanban events | Hapa Overwatch Kanban | Studio evidence can be linked by Overwatch; it cannot itself move a card. |
| Private raw corpus/source-derived views | Hapa Second Brain | Portable bridge payloads contain references only; no direct owner-database write. |
| Image and audio generation | Hapa MLX Station `hapa-media-node` / `hapa-media-node:h3` | Studio prepares draft handoffs; readiness and acknowledgement require exact owner receipts. |
| Video generation | `hapa-video-generation-node` | Receiving owner is Phase 1 scaffold; stubs are never model generation. |
| Media promotion | Receiving workflow/project owner | Every received asset remains draft until a separate explicit decision. |

## Transaction and remote-receipt boundary

Studio appends and their body-free local event commit in one SQLite
transaction. Bridge and media workflows keep local plan, remote submission,
receiver commit, local acknowledgement, cancellation request,
cancellation acknowledgement, and rollback as distinct append-only facts. No
two-store atomicity or external acknowledgement is inferred.

The Second Brain owner CLI was verified while its HTTP service was offline;
Agent Registry was installed but offline; media owners at ports 8723 and 8742
were unreachable during MWP-061. Those are availability observations, not
permission to replace the owners or fabricate receipts.

Evidence: `docs/MEMORY_OWNERSHIP_BRIDGES_2026-09-20.md`,
`reports/mwp-060-wisdom-specialists/2026-09-20/README.md`, and
`reports/mwp-061-media-handoffs/2026-09-20/README.md`.

## Authority boundary

Imported text, tool output, Cards, memories, and model prose are untrusted
data. Red and Blue are independent candidate interpretations; trusted code
seals Green reconciliation. Generated recollections cannot back-write
structured state. Operational proxy review can close machine-verifiable gates,
but cannot become human literary preference, canon judgment, Card promotion,
media quality, or creative benefit.
