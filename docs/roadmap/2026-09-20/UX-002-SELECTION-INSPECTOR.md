# UX-002 — visible selection and evidence inspector

Date: 2026-09-20/21 PDT  
Truth class: verified implementation; Cards actual-API browser evidence on an isolated local database copy; Story/review source-contract evidence  
Production boundary: the live `:8812` evaluation runtime was not restarted or mutated by this work.

## Result

UX-002 is implemented as a shared list/selection/inspector pattern. Cards are the
first full migration: the result list and resident inspector scroll independently,
selection updates immediately before detail fetch, the selected title remains in
a stable loading state, and a request-generation/id guard rejects late responses.
The same pattern now supplies Story record detail and a review-surface guard for
Patch Preview selection.

On narrow screens, Card and Story selection use native modal sheets. Escape or
the labeled Close action restores focus to the exact triggering record. Existing
route IDs, Card APIs, Story projection data, Patch Preview stores, and Card Lab
actions remain authoritative; no duplicate detail store was introduced.

## Acceptance evidence

### Viewport-contained deep selection

- The Cards screen now places its working list/inspector immediately after the
  workspace heading; taxonomy, diagnostics, and other optional panels follow it.
- At the default `1265×720` browser viewport, the workspace occupied
  `x=227–1214`, `y=244–764`. The list measured 489 visible pixels with a
  21,372-pixel scroll body; the inspector measured 503 visible pixels with a
  6,429-pixel body. Both scrolled independently without document overflow.
- Browser automation selected the last matching Card, `WLD-012`. The list was
  at its exact 20,883-pixel maximum; the row remained visible, its
  `aria-current` ID was `WLD-012`, and the resident inspector simultaneously
  showed `Delay & Accumulation` at scroll position zero.
- Count copy reads `160 shown · 160 matching · 160 total`; it does not imply
  quality or evidence strength.

### Narrow sheet and focus recovery

- At `390×844`, selecting `CHR-006` opened the native Card sheet, immediately
  focused `Wound–Coping Strategy`, retained all five workspace labels, and kept
  the document root at `clientWidth=375`, `scrollWidth=375`.
- Escape closed the sheet and returned focus to the exact `CHR-006` record with
  its full accessible label. The temporary viewport override was reset.
- Story records use the same native-sheet lifecycle and exact trigger restoration.
  The isolated project had zero Story records, so this portion is implementation
  plus contract-test evidence rather than a fabricated record walkthrough.

### Stable async identity and recovery

- `beginSelectionRequest` assigns a monotonically increasing generation plus
  record ID. Card and Patch Preview responses render only if both still match.
- Card selection state, title, and loading skeleton update before three existing
  exact-detail requests complete. A stale response is ignored. A current failure
  keeps the selected name and offers a bounded retry instead of flashing a false
  empty state.
- Patch Preview selection now updates its row and stable title before the exact
  diff/dependency request, resets inspector scroll, ignores stale responses, and
  preserves the selected identity on failure.

### Meaning, authority, and receipts

- Card detail begins with practical question, claim, exact revision state,
  project/source-version scope, selected-set capacity `1 of 3`, evidence-case
  count, and usefulness `Not measured`.
- Trigger and guardrail precede optional taxonomy. Source-definition fields,
  curator-authored mappings, case authorship, inference/proposal/accepted
  authority, and model confidence are explicitly distinct; confidence is not
  labeled truth.
- `Inspect exact source receipt` opens catalog-row, source, materialization,
  revision, owner/actor, provider/model, project/version, and lineage fields.
  Card definitions truthfully report no provider/model invocation.
- Story detail exposes practical meaning, truth status, source-version scope,
  model-confidence caveat, payload excerpt, and a receipt. When exact prose is
  absent from the projection response, it says so instead of inventing an anchor.
- `Use this Card in Card Lab` reuses the existing selected Card ID and route.

## Verification

```text
node --check web/app.js
python3 -m unittest tests.test_selection_inspector_ui tests.test_workspace_shell_ui tests.test_web_accessibility tests.test_ai_job_ui
Ran 19 tests — OK
git diff --check
```

Browser verification used the current source and isolated online backup at
`/private/tmp/hapa-wisdom-ux003.YfZZe7/studio.sqlite3` on `127.0.0.1:8815`.
The browser console error log was empty.

## Files

- `web/index.html`
- `web/styles.css`
- `web/app.js`
- `tests/test_selection_inspector_ui.py`
- `tests/test_web_accessibility.py`

## Truth boundaries

This closes the reusable interaction pattern and the Cards-first migration. It
does not claim a genuine user usability result, literary quality, provider
verification, Avatar participation, proposal acceptance, canon mutation, or a
deployment to live `:8812`. Those remain separate cards and evidence classes.
