# Promise and M.I.C.E. thread workspace

Story World → Promise threads is a read-only projection of the append-only
narrative-thread ledger. It makes the recorded lifecycle, nesting, evidence,
provenance, and deterministic alerts usable without turning them into canon or
automatic literary judgment.

## Evidence class and status language

- `source-text` evidence is an exact manuscript span sealed to project,
  manuscript version/digest, chunk/digest, Unicode offsets, quote digest, role,
  and record digest.
- Thread state is an interpretation. It is either a `confirmed`
  human-interpretation or a provider `hypothesis` with execution, run, provider,
  model, and invocation provenance. The UI never upgrades one class into the
  other.
- `open` and `progress` mean an existing evidence-backed record is unresolved.
  No record means missing evidence, not resolved, failed, dormant, or absent in
  the story.
- `payoff` is terminal. `fulfilled`, `partial`, `false-promise`, and `uncertain`
  remain separate assessments; the UI does not collapse them into pass/fail.

## Ledger, nesting, and braid

The table-first ledger shows state, title/statement/ID, hybrid thread types,
parent/depth, current scene, evidence count, and linked tickets. Filters cover
free text, every supported promise/question/M.I.C.E. type, unresolved/payoff,
and deterministic attention. Matching and recorded totals remain visible.

The alternate nested braid is a second projection of the same current records.
Indentation uses only `parentThreadId`. A braid annotation appears only when
current states share an exact `sceneId` or evidence-record digest. It never
infers thematic or subplot similarity. Parent and child buttons preserve exact
identity navigation. The state history displays open → progress → payoff order,
the residual after each record, the exact per-thread predecessor, and the next
successor or `No successor record`. Parent payoff remains ledger-blocked until
active children close.

## Alerts, evidence, and recovery

Alert tickets are deterministic consequences of declared metadata:

- `dormant`: current active scene lags the latest observed thread scene by the
  configured gap;
- `false-promise`: the payoff was explicitly assessed `false-promise`;
- `scale-mismatch`: declared scope and payoff scale differ by at least two.

Each ticket links the exact thread, scene, record, and evidence digests. It does
not decide whether dormancy is harmful, whether payoff quality is good, or
whether a promise was artistically false.

Opening evidence re-fetches the current manuscript and hierarchy, then validates
project, manuscript version/digest, chunk/digest, offsets, and exact quote before
opening the smallest containing hierarchy unit. Drift or an older unavailable
version fails closed; no approximate source jump is used.

Loading keeps prior conclusions out of view. Empty means no recorded thread
evidence; no-match means filters excluded all recorded rows. Unavailable offers
retry and explicitly infers no resolution state. Replay reconstructs record,
source, scene, semantic/temporal bindings, nested closure order, and projection
head. The browser additionally compares pre/post projection digest and record
count to verify zero ledger writes.

## Authenticated read API

- `GET /v1/projects/{projectId}/narrative-threads`
- `GET /v1/projects/{projectId}/narrative-threads/history`
- `GET /v1/projects/{projectId}/narrative-threads/replay`

Reads require empty bodies and accept no query fields. Unknown projects/routes
and mutation attempts fail closed. The Studio surface never changes manuscript,
Story Objects, canon, accepted head, or external systems.

## Verification

```sh
python3 -m unittest tests.test_narrative_threads tests.test_narrative_thread_surfaces tests.test_promise_thread_ui
node --check web/promise-threads.js
```
