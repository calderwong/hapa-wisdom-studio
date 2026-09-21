# UX-005 — core usability and recovery verification

Date: 2026-09-20 PDT  
Truth class: verified implementation; automated browser and integration evidence against isolated local fixtures  
Human boundary: the operator authorized operational proxy decisions. No result below is relabeled as genuine human usability or literary judgment.

## Result

All ten `UI_SPEC.md` acceptance walkthroughs have engineering evidence on the
actual integrated Studio. The pass found and fixed four concrete defects:

1. Blind Review offered a tie but no explicit abstention.
2. Narrow-screen text fields were 42px high and disclosure summaries could be
   18px, below the shared 44px target.
3. the compact Activity control lost the word “Activity” from its accessible
   name when its visible label was hidden;
4. failed source ingestion retained the draft but its message did not state that
   storage failed and the source draft remained present.

The Activity dialog now also defines four authority-sensitive terms globally:
proposal, accepted, verified capability, and unmeasured quality. The definitions
keep technical readiness, manuscript authority, and literary judgment separate.

## Walkthrough matrix

| # | Integrated result | Evidence class | Observed elapsed / errors / help |
|---|---|---|---|
| 1 | Initial load named `Bounded Writer`, source `msv-d2dd033058864889`, local storage/API health, and `Resume Chapter One`. | Live isolated browser fixture | Context appeared on the first loaded view; resume required one action. 0 errors, 0 help requests. |
| 2 | At 1440×900 the last Card, `WLD-012 — Delay & Accumulation`, was selected by keyboard after deep scroll. Its row and resident detail remained visible together. | Live isolated browser fixture | Selection rendered in under 1s after activation. 0 errors, 0 help requests. |
| 3 | At 390×844, `CHR-006` opened in the native selection sheet; Escape closed it and restored focus to the exact invoking row. At the 200%-zoom equivalent width and at 390×844 there was no document overflow. | Live isolated browser fixture | Sheet open/close each completed in under 1s. 0 errors, 0 help requests. |
| 4 | The Manuscript guide retained project, immutable source version, unit, Unicode offsets `0–94`, source/passage digest, and exact text. NAR-007 was required and checked, its inferability guardrail was visible, and capacity was one of three Cards. | Live isolated browser fixture plus UX-004 persisted-run evidence | The guide opened in under 1s; the earlier bounded run, plan decision, and Review handoff each rendered in under 1s. 0 errors, 0 help requests. |
| 5 | A persisted provider-blocked job reopened after a fresh page with its one failed exact unit, saved scope, run ID, source version, attempt, and `Resume exact work`. No technical JSON was needed. | Live isolated browser fixture from UX-003 plus current API/UI regressions | Fresh-page recovery was visible on load. 0 duplicate jobs, 0 help requests. |
| 6 | Stop-requested, acknowledged-stop, partial, retry, attempt, lease, and checkpoint states remain distinct. Cancel/resume integration reused the same durable job and checkpoint contract without duplicate inference. | Current API/CLI integration tests plus UX-003 live browser evidence | Automated suite completed within the 20.923s combined run. 0 product errors, 0 help requests. |
| 7 | Trusted Review shows exact hunks, stale-baseline eligibility, partial decision/materialization, independently checked Sentinel, accept/reject/rollback lineage, and the separate accepted-head gate. Tests exercise a multi-operation partial acceptance and prove exactly one new version only at authenticated head acceptance. | Current UI/API integration tests plus WIS-143 live eligible fixture | Automated suite completed within the combined run. 0 product errors, 0 help requests. |
| 8 | Blind Review now exposes Sample A, Sample B, tie, and abstain while version mapping remains hidden until explicit seal. An all-abstain result is `insufficient-judgment`; no proxy result becomes human evidence. | Live integrated UI plus backend/API/CLI integration tests | Options rendered immediately. 0 errors, 0 help requests. |
| 9 | Provider unavailability leaves deterministic writing/browsing available. With the isolated server stopped, submitting `UX-005 retained draft — storage offline verification.` displayed `Storage write failed; source draft retained. Failed to fetch`, retained the exact textarea value, and performed no write. | Live isolated browser failure drill plus UX-003 provider-offline evidence | Failure surfaced in under 1s. 0 data loss, 0 help requests. |
| 10 | The Activity truth key defines the four terms in plain language and labels literary quality as unmeasured. | Live integrated UI plus automated proxy inspection | Dialog rendered in under 1s. Automated comprehension proxy passed; genuine user explanation was not performed and is not claimed. |

Elapsed values are observed UI action-to-state bounds, not a formal human-study
distribution. “0 help requests” describes the automated/operator-proxy runs; it
is not evidence that a representative user would need no help.

## Responsive and accessibility evidence

- At 390×844, the full Activity dialog measured 337×828 at x=19/y=8 and had no
  horizontal overflow.
- At both 390×844 and the 640px 200%-zoom equivalent, the document had no
  horizontal overflow and the smallest visible button, input, select, textarea,
  or summary measured exactly 44px.
- Five workspace names remain textual—Write, Story, Cards, Review, Learn—rather
  than number-only navigation.
- Escape-to-trigger focus recovery passed on the narrow Card selection sheet.
- Reduced-motion CSS disables transition and animation globally under
  `prefers-reduced-motion: reduce`; existing automated contrast assertions pass.
- The compact Activity button retains an explicit accessible name even when its
  visible state label is hidden at the narrow breakpoint.
- The final browser console warning/error log was empty before the intentional
  storage outage. The outage itself produced the truthful in-product error and
  no captured console warning/error.

## Regression and authority verification

```text
python3 -m unittest \
  tests.test_core_usability_walkthroughs \
  tests.test_workspace_shell_ui tests.test_selection_inspector_ui \
  tests.test_guided_change_ui tests.test_web_accessibility \
  tests.test_ai_jobs tests.test_ai_job_surfaces tests.test_ai_job_ui \
  tests.test_rewrite_review_ui tests.test_partial_merge_acceptance_ui \
  tests.test_partial_merge_acceptance tests.test_blind_evaluation \
  tests.test_blind_evaluation_surfaces tests.test_author_ui

Ran 116 tests in 20.923s — OK
```

The socket-backed tests used ephemeral localhost ports outside the filesystem
sandbox. They verified current browser/API/CLI project scope, authorization,
idempotence, replay, recovery, accepted-head authority, blind sealing, and
provider truth without changing the live evaluation database.

## Files

- `web/index.html`
- `web/app.js`
- `web/styles.css`
- `web/ai-jobs.js`
- `web/ai-jobs.css`
- `hapa_wisdom_studio/blind_evaluation.py`
- `tests/test_blind_evaluation.py`
- `tests/test_core_usability_walkthroughs.py`

## Remaining truth boundary

Engineering usability gates are satisfied. No qualified external user study or
genuine human literary comparison was performed. Such evidence remains a
separate future observation and cannot retroactively change these proxy labels.
