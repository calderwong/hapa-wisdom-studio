# WIS-055 · Promise and M.I.C.E. thread workspace evidence

Date: 2026-09-20  
Card: `wis-055-promise-thread-ui`  
Authority: implementation and operational-proxy verification only

## Outcome

Implemented an authenticated, read-only Promise thread workspace over the
existing append-only narrative-thread ledger. The table-first ledger preserves
open/progress/payoff order, hybrid promise/question/M.I.C.E. classifications,
explicit nesting, exact-source evidence, provider/human provenance, bounded
deterministic alerts, and zero-write replay.

## Acceptance mapping

1. **Open/progress/payoff/closure order is clear**
   - Current rows say `OPEN · unresolved`, `PROGRESS · unresolved`, or
     `PAYOFF · fulfilled|partial|false-promise|uncertain`.
   - Thread detail renders the entire ordered chain with each exact predecessor,
     residual, and successor or `No successor record`.
   - Missing rows are labeled as no evidence, never an inferred resolution.

2. **Nested and braided threads are supported**
   - Parent/depth and exact child links appear in both ledger and inspector.
   - The alternate braid indents only from `parentThreadId` and reports overlap
     only from an exact shared scene/evidence identity.
   - The live fixture showed two children under one active parent and an exact
     scene-4 braid between a fulfilled Event/Character child and an unresolved
     provider-hypothesis Milieu/Question child.

3. **Dormant threads link to tickets**
   - Dormant, false-promise, and scale-mismatch chips open stable ticket detail
     with exact thread, scene, record, evidence digests, declared calculation,
     and no-automatic-literary-verdict boundary.
   - The live fixture showed three dormant tickets plus one false-promise and
     one scale-mismatch ticket.

4. **Scoped residual and successor link**
   - Added authenticated body-free projection/history/replay routes scoped to
     one project. Closed queries, non-empty bodies, unknown projects/routes, and
     browser mutations fail closed.
   - The progressing live parent showed its opening record's exact progress
     successor and the current progress record's unresolved residual with no
     successor.
   - `wis-056-pov-knowledge-matrix` remains the dependency-safe next card.

5. **UI states, provenance, recovery, and evidence class**
   - Explicit states cover loading, empty, no-match, selected, filtered,
     unavailable/no-fallback, stale source, retry, replay-pending/pass/failure.
   - Exact source open re-fetches and validates project, manuscript version and
     digest, chunk and digest, Unicode offsets, quote, and current hierarchy.
   - Human-confirmed interpretation and provider hypothesis stay visibly
     distinct from exact `source-text` evidence.
   - Replay verifies record/source/scene bindings, closure order, visible head
     digest/count stability, zero ledger writes, and no canon/head mutation.

## Product and API files

- `hapa_wisdom_studio/narrative_threads.py`
- `hapa_wisdom_studio/server.py`
- `schemas/narrative-thread-history.schema.json`
- `web/promise-threads.js`
- `web/promise-threads.css`
- `web/index.html`
- `web/app.js`
- `docs/PROMISE_THREAD_WORKSPACE.md`
- `docs/NARRATIVE_THREADS.md`
- `docs/API_CLI_UI.md`
- `docs/roadmap/2026-09-20/UI_SPEC.md`
- `hapa-node.json`

## Automated verification

Command:

```sh
python3 -m unittest \
  tests.test_narrative_threads \
  tests.test_narrative_thread_surfaces \
  tests.test_promise_thread_ui \
  tests.test_temporal_model \
  tests.test_temporal_surfaces \
  tests.test_timeline_ui \
  tests.test_author_ui \
  tests.test_causality_graph_surfaces \
  tests.test_causality_map_ui
node --check web/promise-threads.js
node --check web/timeline-workspace.js
node --check web/app.js
```

Result: **48 tests passed in 6.453 seconds**; JavaScript syntax, node manifest and
narrative schema JSON, and whitespace checks passed. The API suite verified
bearer auth, projection/history/replay, exact project scoping, closed body/query
contracts, read-only routing, deterministic alerts, zero-write replay, and
manifest/capability publication.

## Live browser verification

Runtime: loopback Studio at `http://127.0.0.1:8822/#view-story`, project
`project-dc2d65d1e0fc4e68`, projection digest
`356353dee82f97137ff5851fcd9d5a640fcd3223c5968dc5a369cac8e865fda6`.

Observed through the actual API and browser UI:

- Five current threads from eight immutable records: three unresolved and two
  payoff records, two nested threads, five deterministic tickets.
- Human-confirmed hybrid Inquiry/Promise and Character/Event records, plus a
  provider-hypothesis Milieu/Question record whose provider class remained
  explicit.
- Opening → progress successor navigation, current unresolved residual, exact
  parent and two child links, fulfilled payoff, explicit false-promise payoff.
- Attention filtering returned four matching threads without treating the fifth
  as resolved/missing; the total remained five recorded.
- Exact evidence navigation opened the digest- and quote-revalidated manuscript
  Scene; no approximate jump was used.
- Replay verified eight immutable records, source bindings, closure order, zero
  ledger writes, and no canon or accepted-head mutation.
- Desktop: `innerWidth=1280`, document client/scroll `1265/1265`, Promise main
  client/scroll `941/941`.
- At 390×844: `innerWidth=390`, document client/scroll `375/375`, Promise main
  client/scroll `297/297`, braid region client/scroll `282/282`.
- Browser console warnings/errors: zero.

## Evidence truth boundary

- **Implemented:** yes, including API, UI, schema, manifest, documentation, and
  automated tests.
- **Live executed:** yes, against a local SQLite database, HTTP server, and
  browser at desktop and 390×844 sizes.
- **Fixture evidence:** the five threads, eight records, scene bindings,
  provenance, payoff assessments, and alerts are synthetic evaluation records.
- **Operational proxy:** browser walkthrough, keyboard-native controls, filters,
  nesting/braid navigation, exact source navigation, responsive layout, and
  replay verification.
- **Not claimed:** genuine human literary judgment, genuine usability study,
  canon decision, artistic correctness of any payoff/dormancy label, real model
  quality, Avatar participation, or production-scale performance.
