# Verification of the 2026-09-20 planning/design pass

## Observed live baseline
- Live Studio :8812 remains the existing implementation. No production web,
  Python, database, provider or manuscript file was changed by this pass.
- Read-only live Cards inspection at 1417x1152: collection starts at y=4524.83.
- Evaluation checkout b0c22ed and Desktop checkout d95c4e7 were both clean before
  this pass. Their different revision identity is tracked explicitly by OPS-001.

## Existing-contract checks
- `python3 -m unittest tests.test_providers tests.test_provider_contract
  tests.test_provider_qualification tests.test_avatar_council_recovery
  tests.test_avatar_council_recovery_surfaces tests.test_avatar_council_recovery_ui`
  passed **50 tests in 6.534s**.
- First attempt was blocked by sandbox restrictions on localhost fixture sockets;
  rerun with scoped localhost permission succeeded.
- These are deterministic/fixture contract checks, not a fresh model-quality
  benchmark or a live Registry/Council execution. Existing MWP-073 canary evidence
  remains pinned to its recorded runtime.
- `node --check prototype/prototype.js` and `node --check publish-board.mjs`
  passed. No production build or full 1,090-test suite rerun is claimed for this
  documentation/prototype-only change.

## Prototype browser checks (in-app browser)
Synthetic content only; no provider calls, durable project writes or private
source access. Prototype served from its isolated documentation directory on
127.0.0.1:8814; main Studio stays on :8812.

| Check | Observed result |
| --- | --- |
| Five labeled destinations | Write, Story, Cards, Review and Learn render |
| Desktop deep-list selection | DEMO-12 selected at bottom; matching title/content immediately visible in resident inspector; screenshot inspected |
| Search + no-match recovery | 0 matches preserves query; Clear filters restores; NAR-007 produces 1 of 12 |
| Use selected Card | Returns to Write with project/scene/version context and selected Card |
| Preflight | Explicit selected scope, proposal-only authority, local illustrative runtime and no-execution label |
| Partial → stop requested → acknowledged | Distinct state text and preserved results; no premature stopped claim |
| Review selection | Zero selected disables acceptance; one-hunk confirmation produces sample v13; other hunk excluded |
| Undo | Returns the in-memory sample to v12; no file changes |
| 390x844 narrow selection | Visible dialog; Escape closes and restores focus to DEMO-12; screenshot inspected |
| Narrow horizontal overflow | document scrollWidth375 <= viewport390 (scrollbar accounted for) |
| Blind comparison | Tie choice supported; treatment disclosure appears after demo judgment |
| Story table | Source-recorded and inference labels differ; exact-source dialog pattern available |
| Console | No error/warning entries observed during checked interactions |
| Viewport cleanup | Temporary 390x844 override reset |

## Deliberate prototype limitations
- It is a design demonstrator, not a feature-complete Studio replacement.
- Only first-hunk acceptance is implemented; second-hunk acceptance is visibly
  unsupported and disabled. No general merge, editing or persistence exists.
- Run state progression is user-controlled simulation; no elapsed timing,
  model selection, cancellation, token budgets or quality score are real.
- Real API parity, page refresh/resume, stale-response racing, storage failure,
  full keyboard/screen-reader audit, 200% zoom, measured contrast and actual user
  usability timings remain UX-005 production acceptance work. Reduced-motion
  fallback is specified in CSS; an OS-preference runtime audit was not performed.
- Fixture/proxy behavior cannot establish literary quality or genuine human
  calibration. No claims are made that a person tested this prototype.

## Board safeguards
publish-board.mjs checks complete 65-card coverage, preserves all 120 baseline
Done projections (including all 42 MWP cards), validates exact planned fields and
dependency health, detects stale baseline/concurrent appends, preserves original
event-log byte prefixes, and uses stable IDs for idempotency.
Default is dry-run. Final counts, history-preservation assertions and dependency
checks are in publication-receipt.json; a second dry-run checks idempotency.

