# MWP-071 runtime-integrity and engineering release gates

MWP-071 passes with bounded evidence. The focused runtime matrix passed 87/87 tests, and the complete repository suite passed 1,063/1,063 tests in 269.827 seconds.

This increment closed two real gaps:

- OpenAI-compatible structured completions now require an explicit `finish_reason=stop`. Length-truncated or missing-EOS output fails closed as `provider_incomplete_output` before contract validation or state use.
- A deliberately exhausted one-byte history-pilot storage budget fails before source import, leaves zero memory imports, and retains a replay-valid job ledger.

The evidence also covers provider outages and resume, cancellation, leases and heartbeats, source/provider/model drift, malformed JSON, sampler payloads, three-way concurrency fixtures, concurrent decision races, exact token budgets, cache isolation, ACL/security controls, duplicate-write prevention, and live provenance receipts.

Boundaries remain explicit: cold isolated application profiles were measured, but the shared live oMLX service was not restarted for a true model cold boot; the application storage-budget guard was tested, not physical filesystem `ENOSPC`; concurrent live-model capacity and stable p95 latency are not certified. Literary outcomes remain separate from engineering integrity, and full-history expansion remains unauthorized.
