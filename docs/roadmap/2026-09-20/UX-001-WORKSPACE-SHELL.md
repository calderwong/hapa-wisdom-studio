# UX-001 — five-workspace shell and persistent context

Date: 2026-09-20/21 PDT  
Truth class: verified implementation plus isolated local browser fixture  
Production boundary: the live `:8812` evaluation runtime was not restarted or mutated by this work.

## Result

UX-001 is implemented as a task-first Studio shell. Five labeled workspaces —
Write, Story, Cards, Review, and Learn — now organize the twelve existing
surfaces without replacing their IDs, data hooks, or APIs. Settings and Activity
remain global utilities. Direct hashes resolve both `#story` and
`#view-story`, and the last useful view is retained independently per project.

A persistent context bar shows project, document, scene, accepted branch,
source version, and save state. The Write landing screen begins with a compact,
contextual resume action followed by Project Bay and import work; operational
diagnostics no longer consume the first useful screen.

## Acceptance evidence

### Navigation and route preservation

- `web/index.html` exposes five labeled workspace buttons and contextual
  secondary navigation while retaining all twelve original `data-view` values
  and `view-*` section IDs.
- `web/app.js` centralizes workspace/view mapping, current-state rendering,
  keyboard navigation, hash parsing, hash persistence, and per-project view
  memory. Browser activation of Story visibly changed the URL to
  `#view-story`, exposed Story World/Storyboard/Distill, preserved source
  context, and focused the Story World heading.
- Settings stays a button and uses `aria-current` only while selected. Project
  rows likewise remain buttons rather than being exposed as checkboxes.

### Persistent context and unsaved writing

- The global context bar reports the selected project; `source.md`; `Scene 1`;
  accepted branch `main`; exact source version
  `msv-62d00c1c919b4b00`; and Stored/Draft not saved/Draft saved locally.
- Source edits set the state to `Draft not saved`. Project changes, new-project
  creation, and revision-branch changes route through one native Save locally /
  Discard / Stay decision.
- Against an isolated database copy, the synthetic draft
  `UX-001 unsaved project-switch proof.` opened that decision. Stay kept both
  project and draft. Save locally changed to the fixture project with an empty
  import field; returning to the original project restored the exact draft and
  displayed `Draft saved locally`.
- Selecting the already-current project is a no-op, so it cannot erase a
  restored local draft. Successful import clears the local draft only after the
  API accepts the source; failure retains the edit.

### First-screen utility and responsive access

- The decorative Studio preamble is replaced by a compact Continue your
  writing action. Project Bay and source import precede metrics, durable job
  detail, and provider diagnostics in the visual order.
- At `390×844`, all five primary labels remained visible and the document root
  measured `clientWidth=375`, `scrollWidth=375`; the context strip retained its
  own deliberate horizontal scroll for exact identifiers.
- At a temporary `640×700` viewport used as a 200%-zoom equivalent, all five
  workspace labels and the context bar remained visible, the selected Story
  deep link survived reload, and the document root measured
  `clientWidth=625`, `scrollWidth=625`.
- The browser console error log was empty. The temporary viewport override was
  reset after verification.

## Verification

```text
node --check web/app.js
python3 -m unittest tests.test_workspace_shell_ui tests.test_web_accessibility tests.test_ai_job_ui
Ran 16 tests — OK
git diff --check
```

A sandboxed full-suite discovery pass was also attempted but intentionally
stopped after it demonstrated broad loopback socket-denial errors and entered
unrelated catalog-heavy tests. It is not represented as a passing regression
receipt. Full release regression remains governed by the dedicated release
cards.

The browser fixture used the current source and an online SQLite backup at
`/private/tmp/hapa-wisdom-ux003.YfZZe7/studio.sqlite3` on `127.0.0.1:8815`.
Its additional fixture project and local draft did not touch the live database.

## Files

- `web/index.html`
- `web/styles.css`
- `web/app.js`
- `tests/test_workspace_shell_ui.py`
- `tests/test_web_accessibility.py`

## Truth boundaries

This closes shared navigation, context, resume, and unsaved-transition behavior.
It does not deploy current source to `:8812`, verify a provider, activate an
Avatar, claim literary quality, accept generated prose, change canon, or append
Card Experience evidence.
