# WIS-059 — evidence-aware diagnostic heatmaps

Status: scoped implementation and live UI verification passed  
Implementation revision: `b566b45ab878a9ec78d2fdd544237fec33f885cf`  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC

## Result

The Story World now exposes a read-only diagnostic projection through the
authenticated `GET /v1/projects/{projectId}/diagnostic-heatmaps` route and a
native **Story diagnostics** modal. The table-first surface places each exact
hierarchy unit beside pacing, attention, emotion, cognitive-load, voice, and
continuity cells. Every cell exposes its measurement state, value, confidence
and basis, caveat, baseline authority, evidence references, and exact source
span receipt.

The projection preserves upstream evidence classes instead of synthesizing a
single literary score. Deterministic sentence-length and mechanical-complexity
proxies remain labeled proxies. Reader-effect author intent, provider
prediction, and attributed human observations remain separate states. Voice
coverage requires human-confirmed dialogue attribution. Continuity displays a
zero only where an exact sealed model covers the source span, and labels that
zero as no recorded finding rather than proof of continuity. All other missing
evidence is `null` and renders as **Not measured**, never zero.

A focused API/UI/package/accessibility/parity suite passed **42 tests in 5.479
seconds**. A second upstream-store suite passed **36 tests in 4.103 seconds**.
JSON parsing, Python compilation, Node syntax, and `git diff --check` also
passed before the implementation commit.

## Acceptance matrix

| Requirement | Result | Exact evidence |
| --- | --- | --- |
| Metrics show caveats and confidence | Passed. Each metric cell has an explicit evidence state, display value, confidence and basis, caveat, and evidence references. Unknown metrics carry `value: null`. | `DiagnosticHeatmapProjection`; `DiagnosticHeatmapProjectionTests.test_unknowns_are_not_zero_and_source_proxies_keep_exact_spans`; live Pacing detail showed `7.25 words / sentence`, confidence `1.00`, its deterministic basis, comparison, and caveat. |
| Genre-sensitive baselines apply | Passed as navigation context, not a grade. An exact proposed genre contract selects the suspense, literary, romance, speculative, or general family and records the contract revision and digest. | `DiagnosticHeatmapProjection._genre`; `DiagnosticHeatmapProjectionTests.test_exact_genre_contract_selects_labeled_navigation_baseline`; every baseline declares `studio-authored-navigation-range-not-research-standard-or-quality-target`. |
| Heatmaps link to exact spans | Passed. Every cell retains project, manuscript version/digest, hierarchy manifest/projection digest, unit ID, offsets, and source-content digest. Navigation re-fetches and validates them all before opening the source. | Live **Open exact span** action opened the exact Scene 1 manuscript unit and reported that no approximate jump was used; UI contract tests cover the refusal boundary. |
| Original residual scope remains covered | Passed. Six requested diagnostic families are present; the implementation explicitly avoids converting unmeasured quality into a score. | API schema `hapa.diagnostic-heatmaps.v1`, `metricIds`, feature manifest, and `docs/DIAGNOSTIC_HEATMAPS.md`. |
| UI_SPEC states, provenance, recovery, and evidence | Passed for the scoped surface. Loading, error/retry, empty, filtered-empty, table, selected-detail, and responsive mobile states are implemented. | `tests/test_diagnostic_heatmaps_ui.py`; shared accessibility suite; live desktop and 390 by 844 verification. |

## Live runtime verification

The exact committed implementation was launched at
`http://127.0.0.1:8831/#view-story` against a disposable synthetic database.
The browser session loaded the **Relationship Network Proof** project and
verified:

- the authenticated diagnostic endpoint returned `200` and the modal rendered;
- one exact Scene 1 row exposed all six requested metric families;
- pacing showed `7.25 words / sentence`, confidence `1.00`, and a general-family
  comparison range of 8–24 words per sentence;
- attention, emotion, voice, and continuity rendered **Not measured**, not zero,
  because the fixture contains no qualifying records;
- the selected cell displayed the exact 0–153 source span, source unit ID,
  manuscript digest, cell caveat, and authority boundary;
- **Open exact span** validated the receipt and navigated to the exact Scene 1
  manuscript unit;
- a 390 by 844 viewport kept the dialog within the viewport and contained the
  1080-pixel-wide table inside its 388-pixel scroll region with horizontal
  overflow set to `auto`; there was no page-level horizontal overflow.

The disposable fixture intentionally omits Reader Effects, continuity models,
and dialogue analysis. Its four not-measured states verify honest absence
handling; they are not evidence about literary quality. An unrelated Memory
Inspector request is unavailable for this synthetic fixture. The Diagnostics
endpoint and exact-span navigation were independently successful, so that
unrelated unavailable state is not attributed to this card.

## Interface and authority boundary

The endpoint is authenticated, accepts no open query parameters, and is
read-only. Neither loading the projection nor opening an exact span mutates the
manuscript, accepted head, Story objects, analysis records, memory, canon, or
external services. The feature is registered in the node manifest and shares
one backend projection across the browser and authenticated API.

All live records in this verification are deterministic synthetic fixture
evidence. No claim is made about literary quality, hidden reader state,
production readership, canon acceptance, or genuine human judgment. The genre
ranges are Studio-authored navigation aids rather than research standards or
quality targets.

Machine-readable receipt: `wis059-diagnostic-heatmaps-verification.json`.
