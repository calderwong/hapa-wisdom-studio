# Author guide

Hapa Wisdom Studio helps an author inspect a manuscript, choose a bounded Card,
generate or assemble proposals, and make explicit decisions without confusing a
model output with accepted prose. The source remains unchanged until a separate
human acceptance action records exactly what moves to a new accepted version.

## A safe writing loop

1. Open or create a project and import a source you control.
2. Confirm the project, document, scene, branch, and source version in the
   context bar. If the screen says stale, do not accept the proposal.
3. Select a scene or exact span and choose a purpose. Start with one Card—such
   as NAR-007 for causal-chain inspection—and add at most the stated capacity.
4. Read the preflight: what text is sent, which provider/model is active, what
   stays local, the budget, and what authority the run does *not* have.
5. Start once. The durable run ID is the recovery handle. You may leave the
   screen; the job continues or records an interruption independently of the UI.
6. Review baseline and proposal with their exact source digest. Inspect evidence,
   conflicts, unknowns, and protected invariants before deciding per hunk.
7. Accept, reject, defer, or request revision. Rejection preserves evidence.
   Acceptance creates an attributable new event/version; it never rewrites history.
8. Add Card Experience only for an outcome you actually observed. Mark utility
   provisional when there is no genuine human or cohort evidence.

## What the states mean

| State | Meaning | Safe next action |
| --- | --- | --- |
| Not verified | A model is selected but its required capability has not passed a current canary. | Verify the exact capability or continue writing offline. |
| Running | The durable job has known persisted progress. | Open its receipt, request stop, or leave it running. |
| Partial | Some units were saved and at least one failed. | Inspect saved units; retry only failed scope. |
| Proposal ready | Output exists and source is unchanged. | Compare, inspect evidence, then decide. |
| Stale | The bound source/version changed. | Compare versions or run again; do not accept. |
| Accepted | A specific decision advanced a named destination version. | Inspect the new version or append a compensating rollback event. |
| Not measured | There is no valid usefulness or literary-quality evidence. | Run a bounded evaluation; do not infer quality from usage. |

## Privacy and custody

The browser does not acquire arbitrary server-file access. Import through an
explicit local path only when using the CLI. A private project bundle includes
restorable project bodies and may include artifact bytes and original absolute
source pointers; keep it private. A public bundle omits bodies and paths and is
metadata-only, so it cannot restore a project.

Preview either scope before download in Settings. Changing scope invalidates the
previous preview and disables that download until the new preview succeeds.

## Recovery

Use the global run indicator to reopen an interrupted job. A recovered run says
which checkpoints survived and whether the source became stale. For whole data
recovery or project transfer, follow the [recovery guide](RECOVERY_GUIDE.md).
Never “recover” by overwriting a live database or deleting immutable history.

## Safe fixture example

Use an invented passage in a disposable project before private work:

```text
Because Mira hides the map, Jo chooses the flooded road; the delay exposes the lie.
```

Record the fixture as synthetic, run one Card against one scene, verify the
source digest is unchanged, reject or accept the proposal in the disposable
project, and replay the receipt. Passing this exercise verifies the workflow,
not the Card’s literary benefit on a real novel.

