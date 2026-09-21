# wis-148 — Avatar failure recovery

Status: implemented and verified  
Implementation revision: `8348e39f913ad27af2a8eeef58d6226a0c733243`  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC

## Acceptance mapping

1. **A failed seat cannot masquerade as a complete Council — verified.** The
   shared top-bar Activity surface now counts a terminal incomplete Council as
   attention-needed even when no writing project is selected. Its card exposes
   `2 of 3` independently verified seats, one failed seat, no Council verdict
   seal, `partial results accepted No`, and the immutable Council/seat IDs.
2. **Retry preserves prior attempts without duplication — verified.** Recovery
   tests prove one append-only successor reuses completed seats, links one new
   compatible replacement job, preserves the original failure and partial
   evidence, rejects prior/unrelated attempts, is exactly idempotent, and does
   not append Card Experience.
3. **UI, API, and CLI expose recovery choices — verified.** API and CLI recovery,
   retry, replay, and restart-recover projections remain equal. The UI names the
   exact next action and opens the matching recovery card from global Activity.
4. **Timeout and restart recovery — verified.** A timed-out seat remains visible
   and retry-eligible without a remote-stop claim. A persisted retry intent
   interrupted before materialization is recovered exactly once after restart;
   repeated recovery reports it unchanged.
5. **Residual scope — explicit.** Real Registry/Hermes/oMLX execution remains
   successor `WFL-002`. This card does not claim a live production Avatar or a
   remote cancellation acknowledgement.
6. **UI states/provenance/recovery/evidence — verified.** Active, cancellation-
   requested, partial, failed, materialization-pending, retry-eligible, and
   successor-created states have distinct copy. Authority boundaries remain
   visible beside the next action.

## Common Activity integration

The prior recovery workbench was complete but invisible to the Studio's common
run-status count. `web/ai-jobs.js` now loads the body-free Council list globally,
loads recovery projections only for terminal incomplete Councils, and combines
unresolved Council states with durable AI-job status.

- Active Councils count as active runs.
- Terminal incomplete Councils count as attention-needed until an append-only
  successor is created.
- A completed, independently verified, sealed Council does not raise attention.
- A failed parent with a recorded successor remains immutable history without
  permanently inflating the attention count.
- Failure to load Council status stays visibly unknown; it never becomes an
  inferred success.
- “Cancellation requested” is separate from “stopped,” and the surface states
  that local acknowledgement does not prove a remote provider stopped.

## Exact committed runtime evidence

The committed revision ran on `127.0.0.1:8829` against the isolated synthetic
Council database. Browser tab 22 is left open for evaluation at
`http://127.0.0.1:8829/#view-council`.

The top bar visibly reported `1 run need attention`. The Activity dialog showed
the failed Council `avatarcouncil-600136013bda248d30e91561` as `Partial Council ·
recovery available`, with two of three verified seats, one failed seat, no
Council seal, recovery state `Retry Eligible`, next action `Link existing
replacement jobs`, and `remote cancellation confirmed No`. Selecting **Open
Council recovery** closed the dialog, retained Card Lab, scrolled to, and moved
keyboard focus onto that exact Council's retry-eligible recovery card.

The dialog rendered cleanly at the 1265-pixel evaluation viewport with a bounded
internal scroll area, readable state hierarchy, and no visible document-level
horizontal overflow. The exact database passed SQLite `integrity_check=ok` and
contained two Councils and one Council seal. It contains no recovery command;
retry/restart mutation is exercised only in isolated automated fixtures so this
browser proof stays non-mutating.

## Automated evidence

`38` focused AI-job UI, Avatar Council, API/CLI, recovery, and UI tests passed in
`2.369s`. The suite includes:

- failed partial Council/no-verdict and unsealable output;
- exact retry idempotency and fork/reuse rejection;
- timeout recovery without a remote cancellation claim;
- confirmed-cancelled evidence preservation;
- process-interruption/restart materialization exactly once;
- append-only database tamper refusal;
- HTTP/API/CLI/schema parity; and
- global Activity state/copy/navigation and JavaScript syntax.

## Truth and authority boundary

This verification used a synthetic in-memory Hermes lifecycle and a localhost
fixture. Recovery performs no remote request and grants no provider authority.
It does not move the accepted head, change canon or Story state, append Card
Experience, accept partial output, or establish literary quality. A genuine
production Avatar recovery claim still requires `WFL-002`'s current Registry
identity, hardened profile, oMLX binding, live provider lifecycle, and sealed
output evidence.

Machine-readable receipt:
`wis148-avatar-failure-recovery-verification.json`, SHA-256
`313a2d8f93c40eb54e7e8370149647caa14063137213e87601ee7101c7b4fdeb`.
