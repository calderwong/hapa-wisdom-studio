# Durable Storyboard Workbench proposals

The Storyboard Workbench makes modular `edit`, `split`, and `merge` operations
restart-safe without granting them manuscript or canon authority. It extends the
durable Story Artifact store and complements the source-synchronized reverse
outline. Reordering continues to use the reverse-outline plan/event contract;
the workbench does not duplicate or bypass that proven mechanism.

## Truth and authority boundary

Every workbench operation materializes only `proposed` Story Artifact records.
An edit appends a revision to one stable Story Artifact. A split leaves its
source revision untouched and creates two to sixteen proposed artifacts. A
merge leaves every input revision untouched and creates one proposed artifact
whose command manifest preserves the complete source-revision set.

No workbench operation:

- edits manuscript text or creates a manuscript version;
- changes hierarchy units or corrections;
- moves the accepted manuscript head;
- promotes canon;
- invokes a provider; or
- claims Avatar participation.

The resulting Story Artifact current pointer may advance to a proposed revision
for an explicit `edit`. The prior revision remains immutable and replayable.
Split and merge source pointers do not move.

## Durable command and checkpoint model

Before any Story Artifact write, `StoryboardWorkbenchStore.submit` validates a
closed `hapa.storyboard-workbench-command-request.v1` command against:

1. the exact accepted manuscript version and digest;
2. the exact Storyboard projection digest;
3. each current input artifact revision and record digest;
4. operation cardinality and artifact-type rules;
5. every output payload, link, Card, run, Story Object, parent, and causal
   reference; and
6. deterministic output identities with collision rejection.

It then atomically appends an immutable command, a sealed materialization
manifest, and a `submitted` checkpoint. The manifest names every output step,
payload digest, source revision, and authority boundary.

Each Story Artifact write carries the exact provenance method
`storyboard-workbench:<commandId>`. After a step succeeds, the workbench appends
a `step-materialized` checkpoint containing the output artifact/revision IDs,
record digest, payload digest, and post-step projection digest. A final
`completed` checkpoint closes the chain.

If the process stops after an artifact write but before its checkpoint,
recovery finds the exact child or root revision by command provenance, validates
its sealed record and payload, appends the missing checkpoint, and continues
only the unmaterialized suffix. It never repeats the recovered write. Remaining
steps run only while the accepted manuscript and every source artifact revision
are still exact. A real conflict appends a terminal body-free `blocked`
checkpoint; a digest or lineage failure is reported as corruption and is never
repaired.

Both `storyboard_workbench_commands` and
`storyboard_workbench_checkpoints` are guarded by update/delete rejection
triggers. Normal project events receive metadata-only lifecycle receipts.

## Operations

### Edit

`operationPayload` names one `artifactId`, its exact
`expectedRevisionId`, and a complete typed payload. The payload must be an
effective change. Materialization appends one `proposed` revision with the
source revision as its immutable parent.

### Split

`operationPayload` names one current Scene Card or Beat and two to sixteen
complete output `{stableKey, payload}` records. Each output inherits the exact
source hierarchy, Story Object, Card, run, and parent links. The source artifact
is not revised or superseded.

### Merge

`operationPayload.sources` contains two to sixteen unique, artifact-ID-sorted
current Scene Cards or Beats of one type and one exact hierarchy binding. The
output carries the stable union of source units, Story Objects, Card revisions,
and run IDs. If every source shares a parent, that parent is preserved;
otherwise parentage remains explicitly absent. All input revisions remain
unchanged.

## API and CLI parity

| Purpose | Authenticated API | JSON CLI |
| --- | --- | --- |
| Read exact source template | `GET /v1/projects/{projectId}/storyboard-workbench/template` | `storyboard-workbench template PROJECT_ID` |
| Submit and materialize | `POST /v1/projects/{projectId}/storyboard-workbench/commands` | `storyboard-workbench submit PROJECT_ID REQUEST` |
| List commands | `GET /v1/projects/{projectId}/storyboard-workbench/commands` | `storyboard-workbench list PROJECT_ID` |
| Inspect command/checkpoints | `GET /v1/projects/{projectId}/storyboard-workbench/commands/{commandId}` | `storyboard-workbench show PROJECT_ID COMMAND_ID` |
| Replay seals and outputs | `GET /v1/projects/{projectId}/storyboard-workbench/commands/{commandId}/replay` | `storyboard-workbench replay PROJECT_ID COMMAND_ID` |
| Resume incomplete commands | `POST /v1/projects/{projectId}/storyboard-workbench/recover` | `storyboard-workbench recover PROJECT_ID` |

API requester identity is derived from authenticated authority and cannot be
supplied in the body. Reads require an empty body. All workbench routes reject
query fields and unknown request fields. Project scope is taken from the route
or CLI positional argument.

## Machine contracts

- `schemas/storyboard-workbench-command-request.schema.json`
- `schemas/storyboard-workbench-command-aggregate.schema.json`
- `schemas/storyboard-workbench-replay.schema.json`
- `schemas/storyboard-workbench-recovery.schema.json`

## Browser workbench

The Storyboard view includes a **Selected Beat focus** inspector. Selection
begins with one exact reverse-outline source binding and never falls back to
title or text similarity. It displays and can open the verified Unicode
manuscript span, the exact current backing Story Artifact, linked Character and
other Story Object IDs, body-free causal selection-index targets, current
semantic candidates bound to that hierarchy unit, and sealed Card findings
that match both the source scope and the artifact's run/Card-revision lineage.
Missing links remain explicit `Unknown` values. Plot, timeline, world, semantic,
and Card actions open only currently implemented relevant views.

The adjacent **Proposal workbench** exposes edit, split, and merge. The browser
first creates a local review snapshot; no API write occurs at that stage.
**Undo staged proposal** restores the previous local snapshot and **Cancel
staged proposals** clears them. Control/Command+Z works from the staged review
area without stealing native text-field undo, and Escape cancels staged
snapshots. **Create durable proposal** is the only command submission action.
After submission, history is immutable: corrections use another proposal,
while replay verifies outputs and recovery resumes only missing proposal steps
or checkpoints. Recovery is not manuscript undo.

The browser validates the returned template, command aggregates, replay, and
recovery authority before displaying success. It rejects any response that
does not preserve proposed-only materializations, immutable source revisions,
no manuscript/accepted-head/canon mutation, no provider invocation, and no
Avatar participation. Reverse-outline reorder plans remain the sole order-edit
mechanism.

The exact WIS-141 operational verification, including synchronized selection,
keyboard undo, durable proposal creation, replay, API/CLI tests, source-count
custody, and browser evidence, is recorded in
`docs/roadmap/2026-09-20/WIS-141-STORYBOARD-WORKBENCH.md`.
