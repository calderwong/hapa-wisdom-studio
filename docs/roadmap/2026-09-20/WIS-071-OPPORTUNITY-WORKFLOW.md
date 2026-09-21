# wis-071 — append-only opportunity workflow

Date: 2026-09-20 PDT  
Truth class: verified implementation; automated store/API/CLI/UI evidence; live browser execution against an isolated fixture  
Quality boundary: workflow validation does not certify literary quality or constitute genuine human review.

## Result

The Studio now implements the complete `Observed → Eligible → Queued → Active
→ Trial → Validated` workflow. Blocked, deferred, and rejected work remains
visible with its original evidence and every later decision. The original
opportunity ticket is never rewritten; transitions and author-priority changes
are hash-linked append-only events with optimistic tail checks.

The server derives an exact narrative-unit key from the originating analysis
context and enforces one Active/Trial owner per unit. Next work is selected
deterministically from dependency-ready records using queue state, author
priority, creation time, and stable ticket identity. Attempting to start a
lower-ranked item, bypass a blocked dependency, reuse a stale tail, forge the
API actor, or create a second unit owner fails closed.

The Changes workspace replaces the old four-column summary with:

- six primary lanes and a persistent blocked/deferred/rejected archive;
- one prominent plain-language next action;
- selected-record evidence, dependency, risk/gain, source-unit, replay, and
  digest receipts;
- explicit reason and author-priority controls;
- desktop side inspector and responsive bottom-sheet detail;
- read-only workflow recovery.

API and CLI use the same store and projection. Neither path edits prose, moves
the accepted manuscript head, mutates canon, invokes a provider/Avatar, or
certifies quality.

## Browser evidence

An isolated Studio fixture loaded one genuine Card-created opportunity. The
browser observed all nine lanes, one deterministic next action, exact unit
`chapter:chunk-908859fc622d4b05`, dependency status, author/system priority,
evidence, receipts, and zero page-level horizontal overflow at 1265px.

Using the operator-authorized proxy, the disposable record was moved through
Eligible, Queued, Active, Trial, and Validated via the visible UI. The result
contained five append-only events, zero remaining WIP owners, the complete
ordered history, a healthy replay receipt, and a clear empty next-action state.
The recovery control reported `Workflow lineage verified · 5 events`. This was
fixture execution only; no production workspace or accepted manuscript changed.

## Acceptance evidence

- One Active/Trial transaction per exact narrative unit is enforced atomically.
- Dependency blocking and deterministic queue/author-priority ordering select
  the next startable ticket.
- Blocked, deferred, rejected, reprioritized, and reopened histories remain
  append-only and replayable.
- Stale tail digests and invalid state jumps are rejected before append.
- Authenticated API actor identity cannot be supplied by the request body.
- Store, authenticated API, CLI, responsive UI, recovery, and existing Card
  protocol integrations share regression coverage.

## Verification

```text
node --check web/app.js

python3 -m unittest \
  tests.test_opportunity_workflow tests.test_opportunity_workflow_surfaces \
  tests.test_opportunity_workflow_ui tests.test_core tests.test_card_protocol \
  tests.test_parallel_advocates tests.test_dissent_analysis_integration \
  tests.test_web_accessibility tests.test_author_ui tests.test_workspace_backup
Ran 68 tests — OK

git diff --check
```

## Files

- `hapa_wisdom_studio/opportunity_workflow.py`
- `hapa_wisdom_studio/db.py`
- `hapa_wisdom_studio/server.py`
- `hapa_wisdom_studio/cli.py`
- `web/app.js`
- `web/index.html`
- `web/styles.css`
- `tests/test_opportunity_workflow.py`
- `tests/test_opportunity_workflow_surfaces.py`
- `tests/test_opportunity_workflow_ui.py`
- `README.md`

## Truth boundaries

This closes deterministic workflow custody, WIP enforcement, persistent
histories, next-action selection, API/CLI parity, UI navigation, and recovery.
The completed browser lifecycle used owned fixture evidence under the user's
authorized operational proxy. It is not labeled as genuine human literary
judgment, a production trial, a quality improvement, or a canon decision.
