# Editable Rewrite Variant Store

Status: implemented as `hapa-rewrite-variant-store/1.0.0`.

The Rewrite Variant Store turns one exact sealed Writer Generation alternative
into a durable editorial proposal history. It does not generate prose and it
does not accept prose. WIS096 remains the source of provider-generated text;
WIS142 adds append-only requester editing, exact rollback pointers, UI/API/CLI
parity, replay, and interruption audit above that source.

## Truth boundary

Every root captures one `writer_generation_variants` record and its exact:

- Writer variant, generation, request, invocation, and record digests;
- accepted manuscript version, digest, and snapshot reference;
- BranchDiff, Patch Preview proposal/revision, target digest, evaluation unit,
  scope, and affected Story Object IDs;
- allowed operations and exact Unicode code-point source spans;
- protected invariants and intentional ambiguity anchors;
- selected Card revisions and sealed Card protocol runs;
- semantic evidence and counterevidence digests;
- provider, adapter, model, verification, and invocation provenance; and
- WIS137 Enhance or Generate Mode receipt when the source generation was
  dispatched through Mode Orchestration.

The imported revision points to the original Writer branch. A requester edit
does not alter that record. It appends a new revision and a new peer branch
reconstructed from the accepted base. An explicit rollback appends a pointer to
an earlier proposal revision; it never deletes later history.

The store asserts the following authority on every root, revision, list,
template, replay, and recovery response:

| Authority | Value |
| --- | --- |
| Proposal only | `true` |
| Editable by append-only revision | `true` |
| Merge / apply | `false` / `false` |
| Accepted-head mutation | `false` |
| Manuscript version creation | `false` |
| Canon / Story state / Card Experience mutation | all `false` |
| External mutation | `false` |
| Human decision / independent evaluation required | both `true` |
| Avatar participation | `not-invoked` |

## Exact-span editing

An edit request must include every original source slot exactly once, with the
same `spanOrdinal` and `operationId`. Callers supply only replacement text and a
rationale. Trusted code supplies all source coordinates and provenance from the
sealed root, then reconstructs the complete candidate in one ordered pass over
the accepted snapshot.

This design makes out-of-scope text impossible to express through the request
contract. Missing slots, extra slots, repeated identities, mismatched operation
IDs, stale parents, stale accepted heads, no-op candidates, duplicate candidate
digests, and unsupported fields fail closed. The materialized target and
unified diff use a distinct deterministic peer branch and are replayed before
the revision is considered valid.

`scopeValidation.mechanicalOnly=true` describes the limit of that validation:
the host proves exact-span reconstruction and unchanged outside bytes, but does
not certify the edit's meaning, quality, safety, or continuity.

Each stored slot records source and target offsets, source/reference/replacement
digests, operation identity, scope IDs, replacement text, and rationale. The
root retains the source-only span map. Prose bodies remain absent from lineage
events, lists, replay reports, and recovery reports.

## Writer, Mode, and Continuity lineage

The initial revision is an editorial projection of an exact WIS096 Writer
variant. Its `sentinelEligibility` points back to that source Writer identity,
but `rewriteRevisionEligible` is still `false`: Continuity Sentinel must consume
the exact `writer_generation_variants` record, not this parallel projection.

Requester edits and rollback-to-edit pointers remain explicitly ineligible.
They keep the source Writer identity and digest for audit but cannot impersonate
provider authorship or become accepted-head candidates. WIS143's trusted
partial-derived adapter accepts only the current original imported Writer
candidate, or a current rollback pointer that returns exactly to it, and only
when one current human Partial Merge revision and the latest passing source
Sentinel are bound. A future adapter would still be required to give requester
edits genuinely new reviewed Writer lineage; WIS142 and WIS143 do not fabricate
one.

Accepted-head enforcement classifies the actual BranchDiff origin rather than
trusting `sentinelEligibility` or an ID naming convention. A diff materialized
by an `edit` revision, including a rollback pointer that returns to that edit,
fails before a Tool Authority merge receipt, head decision, manuscript version,
or lineage event can be appended. A rollback pointer to the original imported
Writer diff creates no new candidate: that original diff remains eligible only
through its sealed `writer_generation_variants` row and latest current passing
Sentinel. A SQLite trigger independently rejects direct accepted-head inserts
for every diff with an `edit` origin, which also covers rollback-to-edit because
that pointer reuses the edit's diff. The WIS143 partial-derived materialization
record now supplies the one-to-one acceptance identity for the original Writer
candidate: exact Rewrite revision, Partial Merge revision, Writer/Sentinel
records, derived diff, human actor/rationale, and accepted-head CAS are sealed
together and rechecked in the final decision transaction.

If any completed Enhance or Generate Mode receipt references both the source
Writer generation and variant, capture requires the exact receipt ID and record
digest. Replay revalidates its result digest. A direct Writer generation records
`not-routed-through-mode-orchestrator` with null Mode fields. Ambiguous or
mismatched receipts fail closed.

## Durable custody and recovery

`rewrite_variants` stores immutable roots. `rewrite_variant_revisions` stores
immutable, monotonically numbered revisions with exact parent record digests.
SQLite triggers reject update and delete operations. Root and revision
idempotency keys are project-scoped; an exact retry returns the original result,
while identity reuse for different work fails with a conflict.

Editing materializes content-addressed target and diff artifacts plus a peer
BranchDiff before the ledger append. If interruption occurs in that narrow
window, recovery reports the orphaned `rewrite-branch-*` identity. Recovery is
audit-only: it does not delete the branch, synthesize a revision, rewrite
history, repair provenance, or change the accepted head.

Replay verifies:

1. the closed capture request and request digest;
2. the root seal and exact WIS096 source bindings;
3. the WIS137 Mode receipt binding, when present;
4. authenticated revision commands, actor bindings, numbers, parent seals,
   authority, and rollback pointers;
5. deterministic reconstruction from every exact source slot;
6. replacement, candidate-artifact, BranchDiff, and record digests; and
7. the difference between a structurally valid historical proposal and a base
   that is no longer the live accepted head.

Historical replay may therefore be valid while `currentHeadMatchesBase` is
false. New captures and edits require the live accepted head to match the exact
base and fail closed otherwise.

## Closed schemas

- `schemas/rewrite-variant-create-request.schema.json`
- `schemas/rewrite-variant-revision-request.schema.json`
- `schemas/rewrite-variant.schema.json`
- `schemas/rewrite-variant-revision.schema.json`
- `schemas/rewrite-variant-replay.schema.json`
- `schemas/rewrite-variant-recovery.schema.json`
- `schemas/rewrite-review-aggregate.schema.json` (joined read-only review)

Every object in these contracts is recursively closed. Actor identity is never
accepted from a request body. HTTP records
`requester:authenticated-api`; the local CLI records `requester:cli`.

## UI, API, and CLI parity

| Operation | Authenticated API | JSON CLI | Changes workbench |
| --- | --- | --- | --- |
| Discover sources | `GET /v1/projects/{projectId}/rewrite-variant-template` | `rewrite-variant template PROJECT` | Sealed Writer alternative selector |
| Capture | `POST /v1/projects/{projectId}/rewrite-variants` | `rewrite-variant capture PROJECT REQUEST` | Keep as editable proposal |
| List | `GET /v1/projects/{projectId}/rewrite-variants` | `rewrite-variant list PROJECT` | Proposal history rail |
| Inspect root/history | `GET /v1/projects/{projectId}/rewrite-variants/{id}` | `rewrite-variant show PROJECT ID` | Custody and revision detail |
| Inspect exact revision | `GET .../{id}/revisions/{revisionId}` | `rewrite-variant show PROJECT ID --revision REVISION` | Revision cards |
| Trusted joined review | `GET .../{id}/review[?revisionId=REVISION]` | `rewrite-variant review PROJECT ID [--revision REVISION]` | Server-derived diff, eligibility, Sentinel, impact, affected objects, and provenance |
| Append edit/rollback | `POST .../{id}/revisions` | `rewrite-variant revise PROJECT ID REQUEST` | Exact slot editor / append rollback |
| Replay | `GET .../{id}/replay` | `rewrite-variant replay PROJECT ID` | Verify replay |
| Recover/audit | `GET .../rewrite-variants/recover` | `rewrite-variant recover PROJECT` | Verify proposal custody |

The UI exposes honest no-source, no-history, loading, stale, and error states.
It contains no apply or merge control. “Inspect branch & diff” opens the common
Revision Control projection; editing still occurs only through the closed
append-only revision request.

The trusted joined review projection is specified separately in
`docs/REWRITE_REVIEW.md`. It combines this custody history with the exact prose
diff, live acceptance gate, Continuity Sentinel, semantic impact, Story Object,
participant, and Tool Authority evidence without changing accepted state. API,
CLI, and Changes UI consume that same server projection and never infer
eligibility independently.

## Stable failure classes

- `rewrite_variant_contract_invalid`: malformed, open, or unsupported input;
- `rewrite_variant_actor_truth_invalid`: body attempts to claim actor identity;
- `rewrite_variant_writer_source_mismatch` / `_generation_mismatch`: source
  digest disagreement;
- `rewrite_variant_mode_receipt_required` / `_mismatch`: incomplete WIS137
  linkage;
- `rewrite_variant_source_span_mismatch` / `_scope_invalid`: exact span replay
  or edit coverage failure;
- `rewrite_variant_parent_stale` / `_accepted_head_stale`: optimistic tail or
  base mismatch;
- `rewrite_variant_no_change` / `_duplicate_candidate`: no genuine new
  proposal;
- `rewrite_variant_rollback_target_invalid`: rollback does not bind an exact
  earlier revision;
- `rewrite_variant_store_tampered`: immutable seal failure; and
- `rewrite_variant_append_conflict`: append-only concurrency race.

None of these errors falls back to applying prose or widening scope.
