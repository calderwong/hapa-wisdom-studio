# Exact patch impact preview

The patch-preview plane turns one immutable `revision-branch-diff` into a reviewable, human-editable proposal before any future trial. It is deliberately not an apply engine.

## Guarantees

- Every BranchDiff changed span remains visible exactly once, even when a human excludes it from the proposed handoff.
- Baseline and target text are re-read from project-owned content-addressed snapshots. Unicode code-point offsets, before/after text digests, and the canonical unified diff must replay before a preview is returned.
- The proposal is bound to the exact branch record, diff record, accepted-head version/digest, baseline and target snapshots, diff artifact, hierarchy projections, and current Story Object revisions.
- Characters, Scenes, Threads, Timeline, Knowledge, World, and Continuity groups are always present. Empty or unavailable models are labeled rather than silently omitted.
- Declared `affectedStoryObjectIds`, narrative effects, and continuity risks remain `declared-only`. Independent impact comes from exact source chunks, hierarchy intersections, active Story Object edges, current thread-to-Scene bindings, and accepted-head state dependencies.
- Continuity and state models describe the accepted baseline. The unaccepted candidate is explicitly `not-performed` / unknown until a separate analysis produces a new sealed model.
- Human edits append a new proposal revision with an optimistic parent ID/digest. Historical proposal revisions cannot be updated or deleted.
- List and global event records contain metadata and digests only. Exact prose is returned only by an authenticated, project-scoped preview read.

## Bounded operations

Two operation kinds are accepted:

1. `prose-span` binds one sealed BranchDiff span. A human may select or exclude it and edit its rationale. A span cannot be omitted, duplicated, re-offset, or overlapped.
2. `story-state` proposes one JSON value below `/payload/` on a project-owned Story Object already in the BranchDiff scope. It binds the exact current Story Object revision ID/digest and records the current/proposed value digests. It never calls `revise_story_object`.

Changing candidate prose requires a successor immutable BranchDiff and a new patch preview. The preview ledger never accepts replacement prose.

The following operations are absolutely forbidden: `accept`, `partially-accept`, `apply`, `merge-to-accepted-head`, `overwrite`, `delete-history`, `promote-canon`, `external-mutation`, and `invoke-avatar`. Unknown operation kinds; identity, truth, canon, authority, or accepted-head paths; stale heads; stale Story Object revisions; hidden spans; and overlapping state paths fail closed before any append.

## Authority boundary

Every response states:

- proposal only and human-editable by append;
- no trial created;
- no apply authority;
- no manuscript, Story Object, hierarchy, thread, timeline, knowledge, world, continuity, canon, accepted-head, or external mutation;
- no provider inference or Avatar participation.

There is no patch-preview apply, accept, merge, Blind Review creation, provider, or Avatar endpoint. Existing revision acceptance remains a separate explicit human decision plane.

## API

All routes require bearer authentication or the same-origin browser session. Mutations also require the browser CSRF proof. Bodies and query fields are closed.

| Operation | Route |
| --- | --- |
| Build exact create template | `GET /v1/projects/{projectId}/revision-diffs/{diffId}/patch-preview-template` |
| List metadata-only previews | `GET /v1/projects/{projectId}/patch-previews` |
| Create proposal revision 1 | `POST /v1/projects/{projectId}/patch-previews` |
| Read exact current preview | `GET /v1/projects/{projectId}/patch-previews/{proposalId}` |
| Append human edit | `POST /v1/projects/{projectId}/patch-previews/{proposalId}/revisions` |
| Verify immutable replay | `GET /v1/projects/{projectId}/patch-previews/{proposalId}/replay` |

The create body uses `patch-preview-create-request.schema.json`. Append uses `patch-preview-revision-request.schema.json`. An authenticated actor is derived by the server and cannot be supplied in either body.

## CLI

```text
hapa-wisdom patch-preview template PROJECT DIFF
hapa-wisdom patch-preview list PROJECT
hapa-wisdom patch-preview create PROJECT REQUEST.json
hapa-wisdom patch-preview show PROJECT PROPOSAL [--revision REVISION]
hapa-wisdom patch-preview revise PROJECT PROPOSAL REQUEST.json
hapa-wisdom patch-preview replay PROJECT PROPOSAL
```

The CLI uses the same store and request contracts as the HTTP surface. It has no actor override and no apply command.

## UI

Changes → “Preview a bounded patch before trial” provides:

- a keyboard-operable append-only preview list;
- explicit exact-diff loading when a preview is selected;
- before/after text for every changed span;
- seven always-visible impact and coverage groups;
- optional modular Story Object payload proposals;
- append-only edit and reset controls;
- stale-head and Story Object drift blocking;
- replay verification.

The preview panel contains no accept or apply control. The existing accepted-head controls remain visibly separate.

## Schemas

- `schemas/patch-preview-operation.schema.json`
- `schemas/patch-preview-create-request.schema.json`
- `schemas/patch-preview-revision-request.schema.json`
- `schemas/patch-preview-revision.schema.json`
- `schemas/patch-preview-impact-graph.schema.json`
- `schemas/patch-preview.schema.json`
- `schemas/patch-preview-replay.schema.json`
