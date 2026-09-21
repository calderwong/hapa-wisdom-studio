# Narrative Promises, Questions, and M.I.C.E. Threads

`narrative_threads.py` is an isolated append-only ledger for narrative promises, dramatic questions, and M.I.C.E. threads. A thread may carry any ordered combination of `milieu`, `inquiry`, `character`, `event`, `promise`, and `question`; hybrid classifications are first-class rather than coerced to one label.

## Evidence and bindings

Every `open`, `progress`, and `payoff` state cites an exact Scene Story Object revision by ID and sealed digest, a positive scene ordinal, and at least one same-role manuscript span. Spans replay project, manuscript version/digest, chunk/digest, Unicode offsets, quote, and record digest. Optional semantic assertion revisions and temporal-model revisions are pinned by exact IDs and record digests.

Changing source, scene, semantic, or temporal data makes replay fail rather than silently rebasing interpretation. Event payloads contain only IDs and evidence/projection digests, not manuscript quotes.

## Version and closure rules

The project ledger is globally digest-chained, while each thread command also names its own expected state parent. `open` creates an identity; `progress` and `payoff` extend its active head. Thread types, nesting parent, scope level, and nondecreasing scene order remain durable.

Nested threads follow stack-like closure constraints: a parent cannot pay off while any direct or transitive child remains open/progress. A child cannot open before its parent's current scene or beneath a paid-off parent. Payoff is terminal.

Thread claims are either human-confirmed interpretations or machine hypotheses. Provider provenance requires execution, run, provider, model, and invocation identity; deterministic extraction requires a system actor and cannot claim provider execution. Neither automatically becomes canon or literary truth.

## Deterministic alerts

Alerts are mechanical consequences of explicit metadata and always cite the exact current scene, record, and evidence-record digests:

- `dormant`: an active thread's last scene is at least its configured scene-gap behind the latest observed thread scene;
- `false-promise`: a payoff was explicitly assessed `false-promise`; and
- `scale-mismatch`: explicit opening scope and payoff scale differ by at least two on the one-to-five scale.

The store does not infer whether a promise is artistically false, how large a payoff feels, or whether dormancy is harmful. Human/provider claims supply those bounded inputs with truth labels; the alert projection only applies declared arithmetic/state rules.

## Persistence and replay

`narrative_thread_records` is immutable and `narrative_thread_streams` is a rebuildable head pointer. Record updates/deletes and stream deletion are rejected by triggers. Append is idempotent by record ID/command digest and atomic with a body-free event. Replay verifies record chains, exact source/scene/semantic/temporal bindings, closure order, provider truth boundaries, and projection-head integrity without repair or head/canon mutation.

Closed contracts:

- `schemas/narrative-thread-command.schema.json`
- `schemas/narrative-thread-record.schema.json`
- `schemas/narrative-thread-projection.schema.json`
- `schemas/narrative-thread-replay.schema.json`

Focused verification is in `tests/test_narrative_threads.py`.

## Studio integration

The Studio now exposes authenticated, body-free, project-scoped read routes for
projection, history, and replay, plus a scene/source-linked Promise thread
workspace with hybrid filters, nested closure order, exact braid overlaps,
uncertainty, provenance, residual/successor links, and evidence-backed alerts.
The browser routes are deliberately read-only. Core/store append remains the
mutation boundary so provider provenance must still come from trusted executor
context; no automated route may confirm a thread, judge a payoff, mutate a
Scene, or promote canon. See `docs/PROMISE_THREAD_WORKSPACE.md`.
