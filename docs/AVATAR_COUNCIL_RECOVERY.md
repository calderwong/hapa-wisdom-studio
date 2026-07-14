# Avatar Council Failure Recovery

Status: append-only contract, UI, API, CLI, timeout, idempotency, and restart
tests implemented; authorized live Hermes recovery remains unverified.

Store version: `hapa-avatar-council-recovery/1.0.0`

## Purpose and truth boundary

Avatar Council recovery makes terminal incomplete work recoverable without
rewriting the original Council or pretending that a local retry command ran an
Avatar. It is a composition layer over executor jobs already present in the
Studio ledger. It never creates an identity or profile, probes a runtime,
starts or refreshes a job, approves a tool, cancels Hermes, or calls a fallback.

A failed, cancelled, timed-out, output-rejected, or otherwise untrusted seat
continues to appear in its original Council. Completed sibling positions,
independent result seals, failure receipts, and dissent remain visible there.
The original Council cannot receive a partial verdict seal.

## Linear successor lineage

Recovery is allowed only after every original seat is terminal. The request
must bind the exact current parent projection and provide one already-recorded
replacement executor job for every incomplete seat, in original seat order.
Each replacement must preserve the seat's:

- Card ID, revision, and primary/companion/sentinel role;
- stable Registry actor, logical role, and capability contract;
- mode, exact Context Packet, accepted base, and evaluation unit;
- distinct new invocation and executor-job identities.

Prior failed jobs cannot be reused as replacement attempts. A parent Council
may have only one successor command, preventing silent forks. Successful seats
are reused by immutable job reference; failed seats receive the new job
references. The result is a separate successor Council. It remains
`attempt-only-no-council-verdict` until all of its seats independently validate
and a human creates its own aggregate Council seal.

The retry idempotency key and full request are bound together. An exact retry
returns the existing successor. Reusing a parent for different work fails
closed. The command is appended before successor materialization. If the
process stops between those steps, restart recovery deterministically creates
or finds the planned child and appends one immutable materialization receipt.

## Recovery choices

Every recovery projection exposes five literal choices:

1. preserve partial evidence as audit-only, never a verdict;
2. wait while an original seat is still active;
3. use the separately authorized executor cancellation flow, which this plane
   does not call and does not claim happened;
4. link exact already-recorded replacement jobs after terminal failure;
5. continue from a materialized successor and recover that child separately if
   it also fails.

The Card Lab recovery workbench shows those same choices. Its retry form accepts
only existing job IDs. “Finish interrupted local link” may complete a persisted
local command; it does not contact Hermes.

## Authority and non-mutation guarantees

Every retry command requires a default-deny `propose/avatar-execution` Tool
Authority decision bound to the parent digest, replacement seats/jobs, and
planned child ID. Successor Council creation receives its own proposal decision.
Neither authority record grants an external mutation.

Recovery records and materializations reject update and delete. They append no
Card Experience and do not change manuscript versions, the accepted head,
Story Objects, canon, provider selection, Registry state, or external systems.
All projections, replay, and restart reports explicitly report those mutation
flags as false. Reusing completed sibling output by reference therefore cannot
duplicate Experience.

## UI, API, and CLI

| Purpose | Authenticated API | JSON CLI |
| --- | --- | --- |
| Inspect choices and lineage | `GET /v1/avatar-councils/{councilId}/recovery` | `avatar-council recovery COUNCIL_ID` |
| Link exact replacement jobs | `POST /v1/avatar-councils/{councilId}/recovery/retry` | `avatar-council retry COUNCIL_ID --expected-parent-projection-digest DIGEST --idempotency-key KEY --replacement SEAT_ID=JOB_ID` |
| Replay recovery integrity | `GET /v1/avatar-councils/{councilId}/recovery/replay` | `avatar-council recovery-replay COUNCIL_ID` |
| Finish interrupted local materialization | `POST /v1/avatar-councils/{councilId}/recovery/recover` with `{}` | `avatar-council recover COUNCIL_ID` |

Machine contracts:

- `schemas/avatar-council-retry-request.schema.json`
- `schemas/avatar-council-recovery.schema.json`
- `schemas/avatar-council-recovery-replay.schema.json`
- `schemas/avatar-council-recovery-run.schema.json`

## Verification limit

Repository tests use in-memory executor adapters and append-only SQLite. They
prove failed-seat isolation, timeout visibility, exact replacement validation,
idempotency, immutable evidence, zero Experience writes, API/CLI parity, and
restart recovery after a persisted intent. They do not prove remote
cancellation, a production timeout, a live retry, or real Avatar participation.
Those claims require explicit operator authorization, a hardened live Hermes
profile and token, an active Registry identity, and captured real lifecycle
receipts. Until then, the product must remain labeled contract-verified and not
live-Avatar-verified.
