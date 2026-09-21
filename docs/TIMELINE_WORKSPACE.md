# Timeline workspace

The Story World → Timeline workspace projects one append-only temporal model in
two deliberately separate dimensions: story chronology and manuscript/discourse
presentation order. The event table is the primary, searchable interface. The
dual timeline is an optional second view of the same sealed records.

## Evidence class and authority

- Evidence class: `sealed temporal-analysis candidate`, bound to one project,
  manuscript version and digest, accepted-head observation, hierarchy manifest
  and projection digest, exact hierarchy-unit sources, compiler provenance, and
  immutable temporal revision digest.
- A temporal model is not canon. Confidence, exact source support, replay, and a
  conflict-free projection do not promote its ordering to story truth.
- Character and world overlays require exact `storyObjectIds`. The UI displays
  missing bindings as `Explicitly unbound`; it never assigns a character, place,
  or world system from labels or prose similarity.
- Conflict tickets are deterministic diagnostics. Their review history is
  readable, but this workspace has no acknowledge, resolve, dismiss, or reopen
  mutation. An operational proxy is never relabeled as human literary judgment.

## Timescales and navigation

The event table keeps six independently inspectable columns: story position,
stable event identity, manuscript presentations, duration/frequency, exact
history bindings, and explicit story relations. Filters cover known versus
unknown chronology, displacement and repetition, character/world/unbound
overlays, and stable identity search. Shown, matching, and total counts remain
visible. Rendering begins at 50 events and expands in bounded increments.

The dual view has two labeled tracks. Story cards are ordered by
`storyPosition.storyOrdinal`; discourse cards are ordered by
`discourseOrdinal`. Flashbacks and flashforwards retain their displacement label.
Selecting either projection updates the same event inspector.

## Provenance, contradictions, and recovery

The event inspector exposes exact source bindings, occurrences, durations,
frequency declarations, Story Object joins, relations, and non-canon authority.
Source navigation revalidates project, manuscript version and digest, hierarchy
manifest and projection digest, active unit ID, and unit digest before opening a
manuscript unit. A stale or missing binding fails closed without approximation.

Contradiction tickets expose severity, current review-only status, affected event,
occurrence, relation, transition, and source IDs, observation codes, review
history, and the no-auto-resolution authority. Ticket filtering is performed by
the project-scoped API and remains bound to the loaded model revision.

Loading disables model-dependent controls. An unavailable state offers retry and
states that no fallback chronology was inferred. Refresh reloads the authenticated
head. Replay must match the visible model revision and digest, be deterministic,
report zero ledger writes, and confirm no canon or accepted-head mutation.

## Authenticated read API

- `GET /v1/projects/{projectId}/temporal-models`
- `GET /v1/projects/{projectId}/temporal-models/{modelId}`
- `GET /v1/projects/{projectId}/temporal-models/{modelId}/history`
- `GET /v1/projects/{projectId}/temporal-models/{modelId}/tickets`
- `GET /v1/projects/{projectId}/temporal-models/{modelId}/replay`

Reads require empty bodies and closed query contracts. Ticket reads accept only
one optional `revision` and one optional `status`. Cross-project identities and
unknown routes fail closed. The Studio temporal API is intentionally read-only;
append and human review remain core/store-controlled contracts.

## Verification

```sh
python3 -m unittest tests.test_temporal_model tests.test_temporal_surfaces tests.test_timeline_ui
node --check web/timeline-workspace.js
```

Browser verification covers table and dual views, all filters, character/world
overlays, an explicitly unbound event, contradiction detail, exact source open,
zero-write replay, keyboard selection, and a 390 × 844 viewport without
document-level horizontal overflow.
