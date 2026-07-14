# Peer-Blind Parallel Card Advocates

Status: implemented core execution and analysis integration; dedicated live UI/API/CLI attempt controls remain future wiring.

## Design audit

The original verified-provider path invoked selected Cards with a list comprehension. The calls were sequential, and the first exception stopped the run. The later database transaction already prevented partial semantic persistence, but there was no durable council truth artifact, no peer-blindness proof, no per-seat lifecycle projection, and no visible timeout or cancellation attempt outcome.

The parallel council keeps the existing ownership boundaries:

- `CardProtocolExecutor` owns exact Card revision binding, evidence validation, provider response validation, and the sealed `hapa.card-protocol-run.v1` record.
- `ProviderRegistry` owns the verified provider/model selection, invocation, and verification-continuity checks.
- Agent Registry resolution is public discovery evidence only. It may annotate a seat as eligible or unresolved, but it does not execute the Card and grants no writing authority.
- Only a separately resolved executor plus a hardened Hermes run/output seal can establish Avatar participation. These council seats are always `participantType: provider-model`, `avatarParticipation: not-invoked`, and `executorProof: null`.
- Wisdom Studio owns logical-role orchestration and the one post-seal persistence transaction.

## Execution contract

`ParallelCardAdvocateCouncil` accepts one to three unique Cards. The first seat is `primary`; optional following seats use the unique `companion` and `sentinel` roles. Four Cards, repeated Cards, repeated roles, or a non-primary first seat fail in preflight before provider invocation.

Every seat receives:

- the same accepted writing Context Packet;
- exactly one Card ID and role;
- an optional validated Agent Registry discovery document;
- no sibling Card, sibling prompt, or sibling output;
- proposal-only authority with no database or external write authority.

The coordinator snapshots the accepted context binding, current Card revisions, and verified provider/model artifact before dispatch. A thread pool has exactly the number of requested seats, with a start barrier that dispatches every seat before provider inference begins. Each worker opens its own SQLite `mode=ro` connection with `query_only` enforced and runs the existing Card protocol independently. It cannot initialize schema, update metadata, or write semantic state. Invocation IDs, executor session IDs, and protocol run IDs must all be distinct.

The shared `ProviderRegistry` is used concurrently only for its verified read/inference Card path. Workers do not probe providers, change selection, or mutate configuration. Before sealing, the coordinator rechecks the provider verification snapshot, accepted context, Card revisions, and every Card protocol record. Any drift fails the whole council.

## Peer blindness

Each outcome includes a `hapa.card-advocate-peer-blind.v1` proof:

- `visibleCardIds` contains only that seat's Card;
- `peerOutputDigestsVisible` is empty;
- `inputDigest` binds the seat, Card revision, role, and optional discovery resolution;
- the council seal attests that no peer output was shared before sealing.

Peer outputs are synthesized only after the atomic council seal. The analysis path deterministically classifies every pairwise scope, goal, evidence, mechanism, and true-tradeoff disagreement before persistence. It retains the original sealed records and never feeds a synthesized verdict back into a seat.

## Outcomes and atomic sealing

Every seat ends as `completed`, `failed`, `timed-out`, or `cancelled`, with start/completion time, duration, verified provider/model snapshot, participant truth boundary, and either sealed provenance digests or a stable failure document.

A council is complete only when all seats:

1. complete within the council deadline;
2. return valid closed Card protocol records;
3. preserve their original context, provider, and Card revision bindings;
4. prove distinct invocation/session/protocol identities;
5. remain uncancelled until sealing.

Only then does the coordinator publish every `cardRun` and create `hapa.parallel-card-advocate-council-seal.v1`. A failed, timed-out, cancelled, or drifted attempt publishes `cardRuns: []` and `seal: null`. Completed sibling metadata can remain visible for diagnosis, but those records are not released as a partial council.

The analysis engine calls `execute_or_raise`. It performs no semantic writes during worker execution. After a complete council seal, it builds and revalidates one deterministic dissent synthesis before opening the existing transaction. Synthesis failure or exact-binding mismatch produces no run, Card, Experience, transaction, proposal, opportunity, or completion-event write. Only then does the single transaction append the analysis run, all Card run records, all Experience entries, one no-preference revision transaction, one proposal, opportunity observations, and the completion event. If any write fails, that transaction rolls back as before.

## Cancellation boundary

`CouncilCancelToken` is cooperative local seal cancellation. It immediately makes remaining outputs ineligible, cancels work that has not started, records the human/system actor and reason, and returns a terminal cancelled council attempt. A provider transport may still finish an already-dispatched request because `ProviderRegistry` does not expose a remote cancellation primitive. Late outputs cannot mutate the returned attempt, create a seal, or append Card runs, Experience, proposals, or events.

A true remote-stop claim requires provider transport support or a hardened Hermes job cancellation receipt. The council deliberately does not infer that claim.

## Schemas and surfaces

- `schemas/parallel-card-advocate-request.schema.json` — closed preflight request, hard maximum of three seats.
- `schemas/parallel-card-advocate-council.schema.json` — closed terminal attempt and atomic seal projection.
- `schemas/card-protocol-run.schema.json` — existing independently sealed Card result.

Successful verified-provider analysis results include both `advocateCouncil` and `dissentSynthesis`. Both are stored in the analysis output; Council/seal and synthesis/binding digests plus unresolved routing counts are included in the completion event. Deterministic runs expose `dissentSynthesis: null` because no provider Council exists.

Remaining surface work, intentionally outside this core change:

- expose dedicated list/show/status/cancel endpoints for in-flight council attempts;
- add matching CLI commands and a three-seat progress/failure view in the Studio UI;
- persist terminal failed/timeout/cancel attempt reports if product policy wants audit history for non-analysis runs;
- add ProviderRegistry or Hermes remote cancellation receipts where supported;
- expose the post-seal dissent classifications and human tradeoff queue in dedicated UI/API/CLI views without adding acceptance authority.
