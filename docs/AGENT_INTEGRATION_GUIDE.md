# Agent integration guide

Agents integrate through authenticated HTTP or the JSON CLI and should behave
as bounded adapters, not hidden authorities. Discover current capabilities with
`GET /v1/capabilities`, current provider state with `GET /v1/readiness`, and the
declared interface map in `hapa-node.json` before submitting work.

## Authentication and identity

- Browser mutations use the same-origin session plus session-bound double-submit
  CSRF. Automation uses `Authorization: Bearer TOKEN`; never put a token in a URL.
- An authenticated caller is not automatically a human approver, author, canon
  authority, Registry identity, Avatar, or remote-node owner.
- Where an operation accepts an actor, the server resolves or supplies the actor
  from the authenticated boundary. Do not forge actor fields in payloads.
- Resolve Hapa agents through `agent-registry resolve AGENT_ID --role ROLE` only
  when a workflow requires it. Discovery proves a registry match, not execution.

## Contract-first workflow

1. Fetch capabilities/readiness and select the exact operation.
2. Bind project, source version, stable record IDs, and an idempotency key.
3. Validate the request against the named JSON Schema; omit unknown fields.
4. Submit once and retain the returned run/record ID.
5. For work longer than a request, poll the durable AI-job record or its bounded
   event stream. A lost connection means unknown last-known state, not failure.
6. Replay or recover by ID. Retry only an explicitly failed unit or new attempt;
   never replay successful mutations blindly.
7. Store the result digest, actor/provider/model bindings, time, lineage, and
   authority block. Treat outputs as proposals unless the route explicitly
   records an authorized decision.

The exhaustive route and command tables live in
[`API_CLI_UI.md`](API_CLI_UI.md). The public in-app Guide itself is available at
`GET /v1/public-docs` and `GET /v1/public-docs/{documentId}`; it accepts opaque
allowlisted IDs, not paths.

## Durable jobs and cancellation

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job show PROJECT_ID JOB_ID --events
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job cancel PROJECT_ID JOB_ID --reason "Operator pause"
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job resume PROJECT_ID JOB_ID --reason "Resume persisted checkpoints"
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job replay PROJECT_ID JOB_ID
```

Cancellation is cooperative. A local `cancel requested` event is not proof that
an external provider stopped. Late results may be rejected locally without
claiming a remote cancellation acknowledgement.

## Safe fixture example

Use a disposable database, the repository’s synthetic fixtures, loopback host,
and a placeholder token supplied by the test harness. Never place a real prompt,
manuscript body, credential, or absolute private path in a receipt. A fixture
receipt must say `fixture verified`; it must not say `live executed`, `quality
measured`, or `genuine human reviewed` unless those separate facts exist.

## Fail-closed expectations

Unknown JSON fields, stale revisions, ambiguous evidence spans, invalid digests,
unverified capability bindings, missing authority, and non-loopback publication
without the documented TLS boundary must fail without partial mutation. A
provider error must never trigger an unlabelled deterministic fallback.

