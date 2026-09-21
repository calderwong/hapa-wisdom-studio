# Observable Avatar Councils

Status: contract-level implementation complete; live Hermes participation remains operator-gated and unverified.

An Observable Avatar Council binds one to three existing append-only Avatar
executor jobs into a durable roster. It does not create a Registry identity,
create or alter a Hermes profile, append an executor binding, probe a runtime,
start a job, approve a tool, cancel a run, or choose a Council conclusion.

## Truth boundary

Every seat keeps five identities separate:

- the stable Hapa Agent Registry actor ID;
- the requested logical writing role;
- the primary, companion, or sentinel Card role;
- the concrete Hermes invocation and executor session;
- the provider, adapter, model, and capability versions actually bound to the
  immutable executor job.

A Registry resolution or stored profile binding remains eligibility evidence.
Only a completed executor job whose provider request, event chain, Tool
Authority start decision, closed provider response, and output digest all
replay successfully projects `avatarParticipation: verified-executed` for that
seat. Running, cancelled, timed-out, failed, malformed, and output-rejected
seats stay visibly incomplete. The Council never upgrades them into
participation.

The core enforces an ordered one-to-three Card maximum: primary, then optional
companion and sentinel. Cards, Registry actors, executor jobs, invocations, and
Card roles are distinct. Actor identity never doubles as the logical role.
Every seat evaluates the same exact Context Packet and accepted-base digest.

## Failure, dissent, and sealing

The roster exposes actor, role, Card, provider/model, Registry capability,
status, observed duration, Tool Authority decision, executor replay, sealed
result, and safe failure for every seat.

Completed seat positions remain separate. A deterministic dissent projection
shows differences in applicability, literal Card score, action kind and target,
and guardrail risk. It never averages scores, silently prefers the primary
seat, or makes the Creative Director's decision. Partial completed results may
remain visible when another seat fails, but `partialResultsAccepted` is always
false and no Council seal can be created.

A Council seal is possible only when all one-to-three seats are independently
`verified-executed`, every output digest is unique, every executor replay is
valid, every exact external-start Tool Authority record is allowed, and the
accepted head has not drifted. The seal is append-only and records ordered seat,
job, invocation, response, and dissent digests. Council creation and sealing
also require separate default-deny `propose/avatar-execution` Tool Authority
decisions. Neither decision grants a new external mutation.

The Council has no apply, merge, accepted-head, canon, Story Object, Card
Experience, publication, or external-system authority.

## Surfaces

Authenticated API:

- `GET /v1/avatar-councils[?projectId=...&limit=...]`
- `GET /v1/avatar-councils/{councilId}`
- `GET /v1/avatar-councils/{councilId}/replay`
- `POST /v1/avatar-councils` with only `jobIds`
- `POST /v1/avatar-councils/{councilId}/seal` with an empty object

JSON CLI:

- `avatar-council list [--project-id ID] [--limit N]`
- `avatar-council create JOB_ID [JOB_ID ...]`
- `avatar-council show COUNCIL_ID`
- `avatar-council seal COUNCIL_ID`
- `avatar-council replay COUNCIL_ID`

Terminal incomplete Councils have a separate append-only recovery plane:

- `avatar-council recovery COUNCIL_ID`
- `avatar-council retry COUNCIL_ID --expected-parent-projection-digest DIGEST --idempotency-key KEY --replacement SEAT_ID=JOB_ID`
- `avatar-council recovery-replay COUNCIL_ID`
- `avatar-council recover COUNCIL_ID`

It links only already-recorded replacement jobs into a separate successor and
never launches, refreshes, approves, or cancels Hermes. See
`docs/AVATAR_COUNCIL_RECOVERY.md`.

The Card Lab roster consumes the same list/detail projection and shows the
same incomplete seats, failure truth, dissent dimensions, independent seals,
and no-mutation boundary. It contains no control that provisions or launches a
Hermes runtime.

Machine contracts:

- `schemas/avatar-council-create-request.schema.json`
- `schemas/avatar-council-seal-request.schema.json`
- `schemas/avatar-council.schema.json`
- `schemas/avatar-council-list.schema.json`
- `schemas/avatar-council-replay.schema.json`
- `schemas/avatar-council-retry-request.schema.json`
- `schemas/avatar-council-recovery.schema.json`
- `schemas/avatar-council-recovery-replay.schema.json`
- `schemas/avatar-council-recovery-run.schema.json`

## Verification limit

The repository suite uses an in-memory fake Hermes lifecycle with no listener,
credential, token, token file, or external service. That proves request,
authority, lifecycle, failure, dissent, sealing, replay, and surface contracts;
it does not prove that a real Avatar participated. Production verification
still requires explicit operator authorization for a dedicated
bearer-authenticated, no-MCP, plugin-suppressed Hermes profile and active
Registry writing identity, followed by an approved live binding and probe.

WIS-138 closes the observable-roster and fail-closed Council contract with the
exact synthetic lifecycle, API/CLI parity, browser, and recovery evidence in
`docs/roadmap/2026-09-20/WIS-138-OBSERVABLE-AVATAR-COUNCIL.md`. The later
`WFL-002` card owns the distinct live Registry/Hermes/oMLX deployment claim;
fixture verification here must never be relabeled as that live execution.
