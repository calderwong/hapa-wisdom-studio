# Human partial merge selections

The partial-merge plane records a human-final decision over one exact, current Patch Preview. It lets a writer accept some bounded changes and discard others without silently splicing prose or pretending the result is already the manuscript.

The selection plane keeps the accepted subset as a deterministic, read-only projection. The separate trusted acceptance adapter can now materialize that exact projection as a content-addressed snapshot and derived immutable BranchDiff, then record one separately sealed exact human accepted-head decision.

## Integrity guarantees

- The decision binds one exact accepted manuscript head, immutable branch record, current branch-tail BranchDiff, and current Patch Preview revision and impact digest.
- Every Patch Preview operation is classified exactly once as `accept` or `discard`. Missing, duplicate, unknown, or `undecided` operations fail closed.
- An operation excluded by the bound Patch Preview cannot be accepted. A human must append a new preview revision first.
- A genuine partial merge requires at least one accepted and one discarded exact prose span. “Accept all” remains the normal whole-diff decision path; “discard all” is not mislabeled as a merge.
- Exact Unicode source and target offsets, before/after digests, operation digests, selection digests, ticket digests, projection digests, and the seven-step causal chain replay deterministically.
- Overlapping prose ranges or overlapping Story Object paths fail closed. The store never guesses application order.
- The original source BranchDiff cannot be accepted after a partial selection. This prevents discarded spans from returning through the older full-diff path.
- Accepted and discarded spans remain visible in the append-only decision record. Editing a decision appends a successor revision with an exact parent revision ID and digest.
- Historical reads remain available after source movement, while new decision appends require the exact current head, branch tail, preview tail, and Story Object bindings.
- Project-scoped detailed reads may return exact prose. list, event, replay, and recovery records contain only IDs, counts, and digests.

## Causal transaction

Every immutable revision records these linked facts in order:

1. accepted head observed;
2. branch bound;
3. BranchDiff bound;
4. Patch Preview bound;
5. authenticated human selection recorded;
6. discarded operations routed to bounded follow-up records;
7. accepted subset projected read-only.

Each step seals the previous step digest. Replay verifies the chain, record digest, exact discard coverage, source artifacts, and deterministic accepted-subset projection. Recovery audits every project-owned partial merge without applying anything.

## Trusted materialization and acceptance adapter

`PartialMergeAcceptanceStore` is the only positive path for a partial-derived
candidate. It accepts one closed request binding the exact current Partial Merge
revision, current original Writer-backed Rewrite revision, immutable Writer
variant, latest passing source Continuity Sentinel, expected accepted head, new
branch/diff identities, and one explicit `accept` decision identity. Request
body actor claims are forbidden; authenticated transport supplies the human
actor.

The adapter reconstructs the already sealed projected text, verifies its target
and unified-diff digests, writes content-addressed artifacts, creates one derived
BranchDiff, and stores an immutable materialization record. That record preserves
the source Writer and Sentinel as provenance while explicitly recording
`derivedCandidateIndependentlyAssessed=false`; it never fabricates a pass for the
subset. The first call therefore ends at
`materialized-awaiting-derived-sentinel`.

A separate append-only derived Sentinel command must then reassess the exact
materialization. Trusted code binds and replays the derived BranchDiff record,
target snapshot digest, accepted operation set, accepted base, source Writer
Sentinel, and current constitution snapshot. All eleven Sentinel domains and
exact accepted-base/derived-candidate evidence anchors are required. The latest
revision may be blocked and later superseded by another append-only revision;
only a current passing tail enters
`derived-sentinel-recorded-awaiting-decision`. A retry of the original exact
acceptance request can then execute the already sealed human decision.

Materialization remains inert until the exact sealed human decision runs. The
decision identity includes proposal, accepted-head compare-and-swap, actor,
rationale, and request digest. BranchDiff replays those bindings before and
inside the accepted-head transaction. The SQLite trigger independently requires
the current Partial Merge, Rewrite, and Sentinel tails and the exact sealed
decision identity. A newer tail, changed actor/rationale, stale head, handcrafted
digest match, or direct SQL insert fails closed.

Every Studio database connection registers a default-deny, connection-local
permit function. `PartialMergeAcceptanceStore` opens one non-nestable,
thread-local permit only around `BranchDiffStore.decide_head`, bound to the exact
acceptance ID, materialization and request digests, decision and proposal IDs,
human actor, expected head, and rationale. Cleanup runs after success or any
exception, and constructing another acceptance store cannot replace the
Database-owned permit registry. Direct BranchDiff service calls, same-connection
raw SQL, and external SQLite connections cannot inherit that capability;
unrelated manual BranchDiff decisions never enter this trigger path.

The trigger also checks the complete decision record shape, result target and
new accepted version, authority flags, record-digest column binding, and exact
accepted-head Tool Authority audit ID/digest/target. SQLite cannot itself
recompute the application SHA-256 seal. A hostile database owner who drops or
rewrites triggers/files or registers a forged function is outside the process
boundary; immutable replay remains fail-closed and no resistance to such an
owner is claimed.

The durable states are explicit and honest:

- `materialized-awaiting-derived-sentinel`: artifacts and derived BranchDiff
  exist, but no independent reassessment exists;
- `derived-sentinel-blocked`: the latest reassessment fails the threshold;
- `derived-sentinel-recorded-awaiting-decision`: a current reassessment passes,
  but no accepted-head decision committed;
- `accepted-head-recorded-awaiting-result`: the exact decision and new linear
  manuscript head committed, but the adapter result record did not.

Replay and recovery are read-only. Retrying the exact request converges without
duplicating materialization, decision, or manuscript version. Later restoration
uses a new append-only rollback proposal and decision; the accepted-head pointer
is never rewound.

Recovery also deterministically discovers unattached pre-record artifacts,
branches, diffs, and candidate versions. They have no acceptance authority and
remain inert. An authenticated human may append an exact-discovery
`preserve-inert` disposition; this deliberately performs no deletion, cleanup,
adoption, manuscript, Story-state, or canon mutation.

## Follow-up tickets

Each discarded operation must be covered exactly once by one of at most 64 ticket records, with at most 64 operation IDs per ticket. A ticket has one bounded action: `revise`, `reconsider`, or `retire`.

Accepted operations cannot appear in a follow-up ticket. Duplicate or missing coverage fails closed. These are durable internal records with status `recorded-not-dispatched`; the transaction does not create an external task, contact another system, or claim that work was assigned.

## Authority boundary

Only an authenticated actor whose identity is `human` or begins with `human:` can create or revise a partial merge. The actor comes from the authenticated transport and is never accepted from the request body.

The plane performs no manuscript, Story Object, canon, accepted-head, external-ticket, or external-system mutation. It creates no derived branch or diff. It invokes no provider and records no Avatar participation. Its output is inert until the separate derived-BranchDiff and accepted-head workflows complete.

## API parity contract

All routes require bearer authentication or the same-origin browser session. Mutations also require CSRF proof. Request bodies and query fields are closed.

| Operation | Route |
| --- | --- |
| Build an explicit decision template | `GET /v1/projects/{projectId}/patch-previews/{proposalId}/partial-merge-template` |
| List metadata-only transactions | `GET /v1/projects/{projectId}/partial-merges` |
| Record revision 1 | `POST /v1/projects/{projectId}/partial-merges` |
| Read an exact current or historical decision | `GET /v1/projects/{projectId}/partial-merges/{partialMergeId}` |
| Append a human decision revision | `POST /v1/projects/{projectId}/partial-merges/{partialMergeId}/revisions` |
| Replay one immutable chain | `GET /v1/projects/{projectId}/partial-merges/{partialMergeId}/replay` |
| Audit deterministic recovery | `GET /v1/projects/{projectId}/partial-merges/recovery` |
| Materialize and explicitly accept the selected Writer subset | `POST /v1/projects/{projectId}/partial-merges/{partialMergeId}/acceptances` |
| Inspect one acceptance aggregate | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}` |
| Replay exact source, derived, Tool Authority, and head-decision lineage | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/replay` |
| Audit complete and interrupted acceptances without writing | `GET /v1/projects/{projectId}/partial-merge-acceptances/recovery` |
| Build the exact post-materialization Sentinel template | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/derived-sentinel-template` |
| Append an independent derived-candidate Sentinel revision | `POST /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/derived-sentinels` |
| Replay the derived Sentinel revision chain | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/derived-sentinel-replay` |
| Discover inert unattached materialization artifacts | `GET /v1/projects/{projectId}/partial-merge-acceptances/orphans` |
| Append an exact preserve-inert disposition | `POST /v1/projects/{projectId}/partial-merge-acceptances/orphans/dispositions` |

The optional historical selection query is `revision`. The selection routes still have no apply or materialize operation; acceptance is isolated behind the separate closed adapter route and exact human decision.

## CLI parity contract

```text
hapa-wisdom partial-merge template PROJECT PREVIEW
hapa-wisdom partial-merge list PROJECT
hapa-wisdom partial-merge create PROJECT REQUEST.json
hapa-wisdom partial-merge show PROJECT PARTIAL_MERGE [--revision REVISION]
hapa-wisdom partial-merge revise PROJECT PARTIAL_MERGE REQUEST.json
hapa-wisdom partial-merge replay PROJECT PARTIAL_MERGE
hapa-wisdom partial-merge recover PROJECT
hapa-wisdom partial-merge accept PROJECT PARTIAL_MERGE ACCEPTANCE_REQUEST.json
hapa-wisdom partial-merge acceptance-show PROJECT ACCEPTANCE_ID
hapa-wisdom partial-merge acceptance-replay PROJECT ACCEPTANCE_ID
hapa-wisdom partial-merge acceptance-recover PROJECT
hapa-wisdom partial-merge acceptance-sentinel-template PROJECT ACCEPTANCE_ID
hapa-wisdom partial-merge acceptance-sentinel-append PROJECT ACCEPTANCE_ID COMMAND.json
hapa-wisdom partial-merge acceptance-sentinel-replay PROJECT ACCEPTANCE_ID
hapa-wisdom partial-merge acceptance-orphans PROJECT
hapa-wisdom partial-merge acceptance-orphan-dispose PROJECT REQUEST.json
```

The CLI uses the same store, schemas, authenticated human authority, and error codes as HTTP. It has no actor override and no apply command.

## Accessible comparison flow

Changes → Patch Previews → Partial decision presents one keyboard-operable row per exact operation. Each row includes:

- visible before and after text, span identity, and offset range;
- an explicit Accept/Discard radio group with no preselected value;
- the bound preview’s eligible dispositions;
- a required rationale;
- an accessible status label that does not rely on color.

Discarded rows must be assigned to bounded follow-up records before submission. A review summary names every accepted and discarded operation and shows the projected diff beside the original full diff. Focus moves to the first invalid or unclassified row on validation failure. Stale-source warnings disable submission but leave historical comparison and replay available.

The final action is labeled “Record partial decision.” It never says “Apply,” “Merge manuscript,” or “Accept head.” A separate handoff explains that a derived branch/diff and another human decision are still required.

### Accessible trusted-partial acceptance flow

Changes → Complete a trusted partial change presents one append-only record at
a time and keeps its three authority stages visibly separate:

1. **Materialize exact subset** requires a human rationale and explicit
   confirmation. The workbench verifies the current Partial Decision, original
   Writer-backed Rewrite revision, passing source Sentinel, BranchDiff, and
   accepted head before creating an inert derived candidate. It shows no
   accepted-head success at this stage.
2. **Append independent reassessment** displays the exact server-derived
   Sentinel template, materialization, derived diff/target, accepted base,
   source Sentinel, constitution, accepted operation IDs, and current parent
   tail. Every one of the eleven domains and every bound canon constraint has
   an unselected radio group and required rationale. “Unresolved,” “Conflict,”
   “Unknown,” and “Violated” become explicit high-severity blockers; none can
   be interpreted as a pass.
3. **Retry sealed head decision** appears only for a current passing derived
   Sentinel tail. It resubmits the exact sealed request and requires explicit
   human confirmation; it does not create a replacement identity, rationale,
   diff, or decision.

The workbench reconstructs evidence from the exact historical Partial Decision
and exact derived content artifact using Unicode code-point offsets, then
verifies before/after and record digests in the browser. Any project,
acceptance, revision, Writer, Sentinel, materialization, diff, target, head,
constitution, Tool Authority replay, digest, or authority mismatch fails closed
without a success claim. Read-only replay/recovery remains available for every
durable state. Crash-discovered unattached work is listed deterministically and
offers only an explicit append-only `preserve-inert` disposition—never cleanup,
deletion, adoption, Story-state/canon mutation, or an accepted-head move.

## Portable schemas

- `schemas/partial-merge-common.schema.json`
- `schemas/partial-merge-selection-request.schema.json`
- `schemas/partial-merge-follow-up-ticket-request.schema.json`
- `schemas/partial-merge-create-request.schema.json`
- `schemas/partial-merge-revision-request.schema.json`
- `schemas/partial-merge-template.schema.json`
- `schemas/partial-merge-revision.schema.json`
- `schemas/partial-merge.schema.json`
- `schemas/partial-merge-list.schema.json`
- `schemas/partial-merge-replay.schema.json`
- `schemas/partial-merge-recovery.schema.json`
- `schemas/partial-merge-put-result.schema.json`
- `schemas/partial-merge-revision-put-result.schema.json`
- `schemas/partial-merge-acceptance-request.schema.json`
- `schemas/partial-merge-materialization.schema.json`
- `schemas/partial-merge-acceptance.schema.json`
- `schemas/partial-merge-acceptance-aggregate.schema.json`
- `schemas/partial-merge-acceptance-replay.schema.json`
- `schemas/partial-merge-acceptance-recovery.schema.json`
- `schemas/partial-merge-derived-sentinel-command.schema.json`
- `schemas/partial-merge-derived-sentinel-revision.schema.json`
- `schemas/partial-merge-derived-sentinel-template.schema.json`
- `schemas/partial-merge-derived-sentinel-replay.schema.json`
- `schemas/partial-merge-acceptance-v2.schema.json`
- `schemas/partial-merge-acceptance-aggregate-v2.schema.json`
- `schemas/partial-merge-acceptance-replay-v2.schema.json`
- `schemas/partial-merge-acceptance-recovery-v2.schema.json`
- `schemas/partial-merge-acceptance-orphan-disposition-request.schema.json`
- `schemas/partial-merge-acceptance-orphan-disposition.schema.json`
- `schemas/partial-merge-acceptance-orphan-scan.schema.json`
