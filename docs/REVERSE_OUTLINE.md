# Source-synchronized reverse outline

The reverse-outline board turns the current accepted manuscript hierarchy into
an inspectable sequence of Scene and Beat cards. It is a planning surface. It
does not reorder source prose, edit a hierarchy manifest, create a manuscript
version, move the accepted head, promote canon, invoke a provider, or claim
Avatar participation.

## Read model

`ReverseOutlineStore.projection(project_id)` resolves exactly one accepted
manuscript version and its current hierarchy projection. It emits one
reorder-eligible card for every active `scene` and `beat` hierarchy unit. Every
card always exposes these five analytical fields:

| Field | Meaning | Missing-value behavior |
| --- | --- | --- |
| `goal` | What the focal actor or unit is trying to accomplish | Explicit `Unknown — ...` |
| `conflictPressure` | Opposing force, constraint, escalation, or clock | Explicit `Unknown — ...` |
| `decisionChange` | Choice and resulting state transition | Explicit `Unknown — ...` |
| `residue` | Consequence carried into later units | Explicit `Unknown — ...` |
| `readerYield` | Intended reader information, question, emotion, or payoff | Explicit `Unknown — ...` |

The projection prefers the current exact Scene Card or Beat artifact when that
artifact binds exactly one active source unit and its manuscript-version and
hierarchy-projection digests match the accepted source. Otherwise the five
fields remain explicit unknowns. An artifact linked to multiple units, an old
projection, or no active unit appears separately as `planningOnlyCards`; it is
visible but never reorder eligible.

Each source-backed card carries a closed source binding:

- project and accepted manuscript version ID plus manuscript digest;
- hierarchy manifest ID, projection digest, revision number, and current
  correction ID;
- stable unit ID, type, parent, ordinal, title, and source chunk IDs;
- Unicode-code-point `startOffset` and `endOffset` plus exact content digest.

The browser validates these bindings against the loaded manuscript hierarchy
before display. **Open exact span in plain manuscript** resolves the stable unit,
checks the version, projection, offsets, and content digest again, converts the
Unicode offsets safely for JavaScript, and then opens only that source span.

## Reorder lifecycle

Dragging a card, pressing `Alt+Arrow Up` / `Alt+Arrow Down`, or using the named
Move buttons changes only a local proposal draft. Local **Undo staged move** and
**Cancel staged order** restore that in-memory ordering without a write.

Creating a plan sends both the original and proposed unit ID order. Trusted
code requires:

1. the expected manuscript version, manuscript digest, and hierarchy projection
   digest to equal the current accepted source;
2. the original IDs to exactly equal the active source order for that one
   parent/type group;
3. the proposed order to contain the same unique membership;
4. at least one effective position change; and
5. the accepted manuscript head to remain unchanged throughout the transaction.

The resulting `hapa.reverse-outline-plan.v1` is an inert branch plan. It seals
the branch key, rationale, source and proposed orders, exact per-unit source
bindings, derived moves, record digest, actor, and proposal-only authority. Its
`applicationStatus` is always `not-applied`.

The first `proposed` event is appended atomically with the plan. A later
`undo` or `cancel` request must name the exact current event ID and digest and
appends one terminal event. It never updates the proposal record or rewrites the
first event. Database triggers reject update and delete for both tables.

Replay recomputes the plan seal, every event seal, event numbering, parent IDs,
parent digests, and plan binding. Historical plans remain readable after the
accepted manuscript advances and report `sourceStillCurrent: false` rather than
silently rebasing themselves.

## API, CLI, and UI parity

| Purpose | Authenticated API | JSON CLI | Browser |
| --- | --- | --- | --- |
| Show current projection | `GET /v1/projects/{projectId}/reverse-outline` | `reverse-outline show PROJECT_ID` | Storyboard → Reverse outline board |
| List plans | `GET /v1/projects/{projectId}/reverse-outline/plans` | `reverse-outline plan-list PROJECT_ID` | Reorder proposals |
| Create inert plan | `POST /v1/projects/{projectId}/reverse-outline/plans` | `reverse-outline plan-create PROJECT_ID REQUEST` | Create reversible branch plan |
| Show plan and events | `GET /v1/projects/{projectId}/reverse-outline/plans/{planId}` | `reverse-outline plan-show PROJECT_ID PLAN_ID` | Plan history card |
| Append undo/cancel | `POST /v1/projects/{projectId}/reverse-outline/plans/{planId}/events` | `reverse-outline plan-action PROJECT_ID PLAN_ID REQUEST` | Undo proposal / Cancel plan |
| Verify replay | `GET /v1/projects/{projectId}/reverse-outline/plans/{planId}/replay` | `reverse-outline plan-replay PROJECT_ID PLAN_ID` | Verify replay |

All reads require an empty body and reject every query field. Mutations reject
query fields and unknown body fields. Project scope is taken from the route or
CLI positional argument; a plan from another project is not returned.

Plan request shape:

```json
{
  "schemaVersion": "hapa.reverse-outline-plan-request.v1",
  "planId": "outline-plan-opening-pressure",
  "rationale": "Test whether the later scene creates a sharper opening question.",
  "expectedManuscriptVersionId": "msv-...",
  "expectedManuscriptDigest": "<sha256>",
  "expectedHierarchyProjectionDigest": "<sha256>",
  "groups": [
    {
      "parentUnitId": "unit-chapter-...",
      "unitType": "scene",
      "originalUnitIds": ["unit-scene-a", "unit-scene-b"],
      "proposedUnitIds": ["unit-scene-b", "unit-scene-a"]
    }
  ]
}
```

Undo/cancel request shape:

```json
{
  "schemaVersion": "hapa.reverse-outline-plan-event-request.v1",
  "action": "undo",
  "expectedCurrentEventId": "outline-event-...",
  "expectedCurrentEventDigest": "<sha256>",
  "rationale": "Restore the unchanged source order in the planning view."
}
```

## Persistence and machine contracts

The append-only origin records are `reverse_outline_plans` and
`reverse_outline_plan_events`. The normal project event stream receives
metadata-only proposal/action events; it receives no manuscript body.

The machine contracts are:

- `schemas/reverse-outline-projection.schema.json`
- `schemas/reverse-outline-plan-request.schema.json`
- `schemas/reverse-outline-plan-event-request.schema.json`
- `schemas/reverse-outline-plan.schema.json`
- `schemas/reverse-outline-plan-replay.schema.json`

The node advertises `source-synchronized-reverse-outline`,
`append-only-reverse-outline-reorder-plans`, and
`accessible-reverse-outline-reordering`. Every response repeats the authority
boundary, including `proposalOnly: true`, all manuscript/head/canon mutation
flags as false, provider invocation as not invoked, and Avatar participation as
not invoked.

## Verification

Focused tests cover exact Unicode spans, five-field cards, exact versus
planning-only artifact mapping, membership and stale-source rejection,
append-only events and replay, historical readability, accepted-head
non-mutation, API/CLI equivalence, authentication and project scope, browser
route parity, drag and keyboard behavior, local and persisted undo/cancel, and
responsive atomic card states:

```bash
python3 -m unittest \
  tests.test_reverse_outline \
  tests.test_reverse_outline_surfaces \
  tests.test_reverse_outline_ui -v
```
