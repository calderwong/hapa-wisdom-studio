# WIS-054 · Timeline workspace implementation evidence

Date: 2026-09-20  
Card: `wis-054-timeline-ui`  
Authority: implementation and operational-proxy verification only

## Outcome

Implemented an authenticated, read-only Timeline workspace over the existing
append-only temporal model. Story chronology, duration/frequency, and
manuscript/discourse presentation order remain separate. A table-first view and
an optional dual-axis view operate over the same sealed model revision.

## Acceptance mapping

1. **Multiple timescales are filterable**
   - Primary table separates Story order, stable event identity, manuscript
     presentations, duration/frequency, Story Object histories, and relations.
   - Filters cover stable identity search, known/unknown chronology,
     displaced/repeated/scene/summary presentation, and history overlay.
   - Dual lanes explicitly show `Story chronology` and
     `Manuscript / discourse`; flashback/recap labels remain attached.
   - Shown/matching/total counts remain visible. Rendering is windowed at 50
     events with incremental reveal.

2. **Character/world histories overlay**
   - Exact project-owned `storyObjectIds` join to Character and World/location
     objects. The live fixture showed Mara Vale, Jon Gray, and the Harbor warning
     system in both table and timeline lanes.
   - A fifth live event with no Story Object binding displayed
     `Explicitly unbound`; no label/prose inference supplied a replacement.

3. **Contradictions are inspectable**
   - The ticket index shows severity, current review-only status, stable ticket
     identity and review count.
   - Detail exposes observation codes; event, occurrence, relation and transition
     IDs; exact source bindings; append-only review history; review route; and
     explicit no-auto-resolution/no-canon authority.
   - The live fixture returned eight deterministic tickets including chronology
     cycle, relation-order conflict, story/discourse collisions, duration-order
     conflicts and an implicit ellipsis gap.

4. **Scoped residual and successor link**
   - Added project-scoped, body-free list/get/history/tickets/replay endpoints.
     Reads have closed queries and fail closed for repeated, unsupported,
     unknown, cross-project, non-empty-body, and mutation routes.
   - `wis-055-promise-thread-ui` remains the dependency-safe next card.

5. **UI states, provenance, recovery, and evidence class**
   - Loading disables model-dependent actions and promises no inferred fallback.
     Unavailable, empty/no-match, selected, filtered, unbound, stale-source,
     retry, replay-pending, replay-pass and replay-failure states are explicit.
   - Exact source open revalidates project, manuscript version and digest,
     hierarchy manifest and projection digest, active unit and unit digest.
   - Replay requires the visible head ID/digest, deterministic reconstruction,
     zero ledger writes, and no canon or accepted-head mutation.
   - Evidence class and complete interaction contract are documented in
     `docs/TIMELINE_WORKSPACE.md` and the shared `UI_SPEC.md`.

## Product and API files

- `hapa_wisdom_studio/temporal_surfaces.py`
- `hapa_wisdom_studio/server.py`
- `web/timeline-workspace.js`
- `web/timeline-workspace.css`
- `web/index.html`
- `web/app.js`
- `docs/TIMELINE_WORKSPACE.md`
- `docs/API_CLI_UI.md`
- `docs/roadmap/2026-09-20/UI_SPEC.md`
- `hapa-node.json`

## Automated verification

Command:

```sh
python3 -m unittest \
  tests.test_temporal_model \
  tests.test_temporal_surfaces \
  tests.test_timeline_ui \
  tests.test_author_ui \
  tests.test_causality_graph_surfaces \
  tests.test_causality_map_ui
node --check web/timeline-workspace.js
node --check web/app.js
python3 -c "import json; json.load(open('hapa-node.json'))"
git diff --check
```

Result: **37 tests passed in 4.708 seconds**; JavaScript syntax, manifest JSON,
and whitespace checks passed.

The API suite used an ephemeral live loopback server and verified bearer auth,
list/get/history/ticket/replay reads, project scoping, body-free contracts,
closed queries, read-only routing, raw-prose absence, deterministic replay, and
zero ledger writes.

## Live browser verification

Runtime: loopback Studio at `http://127.0.0.1:8822/#view-story`, project
`project-dc2d65d1e0fc4e68`, model `temporal-model-live-proof`, revision
`wis054-live-revision-1`.

Observed through the actual API and browser UI:

- Table view: five events, five presentations, one flashback, eight tickets.
- Dual view: story order `1,2,3,4,4`; discourse order `1,2,3,4,4`; the event
  first encountered at discourse 1 remained story event 3, while discourse 2
  remained a labeled recap/flashback of story event 1.
- World filter: two exact events. Unbound filter: one exact event, with the
  inspector automatically moving to that visible selection.
- Keyboard Enter selection moved the inspector from event 1 to event 2.
- Exact source navigation opened the digest-revalidated source Scene in the
  Manuscript workspace.
- Replay verified one append-only revision, deterministic reconstruction, zero
  writes, and no canon or accepted-head mutation.
- At 390×844: `innerWidth=390`, document `clientWidth=375` and
  `scrollWidth=375`; Timeline main `clientWidth=297` and `scrollWidth=297`.
  The 890px event table remained inside its intentional 282px horizontal scroll
  region. Browser console warnings/errors: zero.

## Evidence truth boundary

- **Implemented:** yes, including API, UI, manifests, documentation and tests.
- **Live executed:** yes, against an actual local database, HTTP server and
  browser at desktop and 390×844 viewport sizes.
- **Fixture evidence:** the five-event live model, exact Story Object bindings,
  intentional conflicts and source references are synthetic evaluation records.
- **Operational proxy:** browser walkthrough, accessibility, responsive layout,
  filtering, source navigation and replay verification.
- **Not claimed:** genuine human literary judgment, usability study, canon
  decision, correctness of the synthetic chronology as story truth, provider or
  Avatar participation, production-scale performance, or human conflict review.
