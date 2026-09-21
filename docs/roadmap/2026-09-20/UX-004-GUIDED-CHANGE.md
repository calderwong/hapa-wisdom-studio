# UX-004 — selected passage to reviewed, recoverable change

Date: 2026-09-20 PDT  
Truth class: verified UI implementation; automated integration evidence; live browser execution against an isolated fixture  
Quality boundary: the walkthrough accepted a proposal plan under the user's operational proxy. It was not genuine human literary review and did not accept prose, move the manuscript head, or mutate canon.

## Result

The Manuscript reader now connects one exact source scope to the existing Card
and Review systems. A user may select text inside one stable unit—or deliberately
use the whole unit—then open a five-stage guided loop:

1. seal exact project, source version, unit, Unicode offsets, passage digest, and
   displayed prose;
2. describe the purpose and use `NAR-007 — Causal Chain Integrity` with up to two
   optional companion Cards;
3. inspect the exact payload, local runtime, Card capacity, change budget,
   privacy boundary, available ceiling information, and authority before work;
4. start the existing persisted `/v1/runs` contract; and
5. review exact Card evidence and the proposal-plan receipt, then accept, defer,
   or reject that plan before continuing to the authoritative Changes workspace.

The browser creates no alternate job, proposal-variant, decision, or acceptance
store. It reuses the existing Card-run and proposal-decision APIs and hands off
to the existing exact-diff, partial-selection, rollback, Continuity Sentinel,
Tool Authority, and accepted-head surfaces. A stale project, source version, or
source digest fails before execution.

## Runtime and owner independence

The verified-provider option is enabled only when the server-owned
`operations.cardReasoning.available` receipt is true and displays the current
provider/model identity. The deterministic route remains available without a
model. Neither route checks or requires Hermes, Avatar, or media-owner
availability.

Current qualified oMLX evidence remains the pinned record in
`docs/LOCAL_MODEL_MATRIX_2026-09-20.md`: oMLX `0.7.0.dev2` with
`Jundot/Qwen3.8-Flash-Next-oQ4e-mtp` revision
`2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8`, qualification
`provider-qualification-1275a987b5236910c67775aa`. Fresh provider contract and
qualification regressions passed here. This slice did not rerun a live model
and does not claim literary superiority.

## Browser evidence

An isolated Bounded Writer fixture opened Chapter One in the Manuscript reader.
The guided surface sealed the whole stable unit as an exact passage:

- unit `unit-chapter-e347491c7877993a2403`;
- source version `msv-d2dd033058864889`;
- Unicode offsets `0–94`;
- passage/source digest
  `c545e3487b6bf1c5d5ea5169458efe5adb3bf8821cb8930da7a233714b60745a`.

The visible preflight showed NAR-007 as one of three Card slots, the 94-character
payload, deterministic local execution, proposal-only change budget, passage-
only privacy boundary, explicitly unavailable numeric token/time ceilings, and
no accepted-prose/canon authority. Starting the run created:

- run `run-3ab1ea7b26fe42c6`;
- revision transaction `revision-df2a387ffc594c3c`;
- proposal `proposal-d0be64834922471c`.

The plan-only acceptance was recorded with a rationale; the accepted source
remained unchanged. “Continue in Review” opened `#view-changes`, where the live
fixture displayed the integrity-verified diff, partial-change workbench,
proposal rollback lineage, current Sentinel/authority receipts, and the
separate accepted-head decision. Browser logs contained no errors or warnings.

At `390×844`, the dialog occupied the viewport without page-level horizontal
overflow, retained all five stages, and measured every visible dialog input,
select, textarea, and button at a minimum of 44px high. The temporary viewport
override was reset after verification.

## Acceptance evidence

- Exact selection math converts DOM code-unit offsets to Unicode code-point
  offsets and binds them to the current stable unit and manuscript digest.
- NAR-007 is fixed as the starter Card; duplicate removal, Card existence, and
  the three-Card maximum fail closed before the request.
- The guided surface uses `/v1/runs` and the existing proposal-decision route;
  it adds no server route or truth store.
- The user can inspect the precise proposal-plan receipt and move into the
  trusted Review workbench. Accept/defer/reject preserves source and lineage.
- Exact partial acceptance and one-new-version behavior remain implemented by
  the previously verified trusted partial-acceptance path; this slice links to
  it rather than duplicating that authority.
- Provider readiness is server-owned. The current qualified oMLX path remains
  covered by provider tests, while optional Hermes, Avatar, and media owners do
  not gate this loop.
- Closing the dialog restores focus to the invoking passage action.

## Verification

```text
node --check web/app.js
git diff --check

python3 -m unittest \
  tests.test_guided_change_ui tests.test_author_ui \
  tests.test_web_accessibility tests.test_card_protocol \
  tests.test_opportunity_workflow tests.test_opportunity_workflow_ui \
  tests.test_rewrite_review_ui tests.test_partial_merge_acceptance_ui
Ran 66 tests — OK

python3 -m unittest \
  tests.test_providers tests.test_provider_contract \
  tests.test_provider_qualification
Ran 35 tests — OK
```

Total targeted result: 101 passing tests.

## Files

- `web/app.js`
- `web/index.html`
- `web/styles.css`
- `tests/test_guided_change_ui.py`

## Truth boundaries

The live run used a disposable database and deterministic Card evidence under
the user's authorized operational proxy. It proves the guided workflow,
receipts, navigation, responsive pattern, and authority boundaries. It is not
labeled as genuine human literary judgment, proof of creative benefit, a fresh
live-oMLX quality evaluation, an accepted manuscript edit, or a canon decision.
