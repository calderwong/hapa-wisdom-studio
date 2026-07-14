# Durable AI Job Orchestrator

Status: implemented contract and local store
Store version: `hapa-ai-job-store/1.0.0`
Handler version: `hapa-ai-job-handlers/1.0.0`

## Purpose

Novel-scale AI work cannot be treated as one browser request. Semantic distillation, complete Card coverage, independent Card councils, storyboarding, and bounded rewriting may take many provider calls and may outlive a server process. The durable AI job orchestrator turns each request into exact, replayable work units with append-only attempt and output lineage.

The job ledger coordinates work. It is not a creative participant and does not prove that a provider or Avatar participated. A handler may expose separately validated provider or actor provenance in its result. The job itself never invents that provenance.

## State model

The projected states are:

| State | Meaning | Terminal | Can resume |
|---|---|---:|---:|
| `queued` | Initial attempt is waiting for a worker. | No | No |
| `running` | A worker has claimed the current attempt. | No | No |
| `partial` | One or more exact units completed, but the attempt stopped or finalization failed. | Yes | Yes |
| `failed` | The attempt stopped before any unit completed. | Yes | Yes |
| `completed` | Every unit has a successful checkpoint and the domain finalizer completed. | Yes | No |
| `cancelled` | Cancellation was acknowledged locally and late results are not accepted into the job. | Yes | Yes |
| `retry` | A new append-only attempt is queued and linked to its parent attempt. | No | No |

State is derived from immutable events. No job, attempt, event, checkpoint, or output row can be updated or deleted. SQLite triggers enforce that boundary.

Cancellation is cooperative. A running job first records `cancelRequested=true`; it becomes `cancelled` only when the local worker acknowledges the request. The orchestrator never claims that an already-dispatched provider computation was remotely stopped.

## Exact work and retry behavior

Every plan contains ordered units with:

- a stable `unitId` and `unitType`;
- the exact `affectedUnitIds`;
- an immutable `inputDigest`;
- a human-readable label.

Each attempt writes at most one checkpoint for each unit. Completed checkpoints are reused across later attempts. Failed checkpoints remain in history and do not overwrite earlier or later results. A new attempt links to its parent, while the final output links to the attempt that completed it.

An interrupted `running` job is recovered append-only:

- `partial` when at least one successful checkpoint exists;
- `failed` when no unit checkpoint succeeded;
- `cancelled` when cancellation was already pending.

Recovery does not automatically retry work. A human or authorized client explicitly resumes the job with a new idempotency key.

The server recovery surface excludes workers that the live server process currently owns. Because the standalone CLI cannot inspect another process's in-memory worker registry, run `ai-job recover` only after the prior server/worker process has stopped; normal server startup performs that recovery automatically.

## Workflow commit boundaries

| Job kind | Exact durable unit | Checkpoint before domain commit | Finalization behavior |
|---|---|---:|---|
| `semantic-distillation` | One bounded hierarchy unit | Yes; sealed candidate batch and validated provider provenance | Appends each deterministic batch idempotently to the candidate review layer. |
| `card-answers` | One bounded Card-answer request batch | Yes; one validated provider invocation per exact Card batch | Seals complete 160-Card coverage and appends it atomically; no partial coverage is published. |
| `card-council` | One one-to-three-seat independent council | Council itself is an all-or-none sealed result | Publishes no partial Card verdict; seat failures remain attempt evidence only. |
| `storyboard-generation` | One verified provider proposal set bound to exact source, semantic, and Card records | Yes; the validated invocation is checkpointed before artifact creation | Resumes an exact deterministic artifact prefix, creates only missing proposal artifacts, and appends one completion event. |
| `rewrite-generation` | One accepted-transaction, Patch Preview-bounded variant set | The writer store first preserves the provider invocation and can resume materialization | Produces inert peer branches only. It never applies, merges, accepts, moves the manuscript head, or changes canon. |

## Closed inputs

All submissions use `hapa.ai-job-submit-request.v1`. The `input` object is closed by `kind`:

- `semantic-distillation`: optional `manuscriptVersionId`, `unitType`, and `allowTest`.
- `card-answers`: optional `manuscriptVersionId`, `hierarchyUnitIds`, `cardsPerRequest`, and `allowTest`.
- `card-council`: `contextPacket`, one to three `selections`, `analysisRunId`, plus optional requester, timeout, mode, and test-provider flag.
- `storyboard-generation`: `generationKey`, `sourceUnitIds`, `semanticCandidateRevisionIds`, `cardProtocolRunIds`, and optional test-provider flag.
- `rewrite-generation`: a closed `hapa.writer-generation-command.v1` command and optional test-provider flag.

The request `jobId` and `(projectId, idempotencyKey)` both identify immutable work. When the ergonomic API or CLI request omits `jobId`, the Studio derives the same stable ID from the project and idempotency key on every retry. Repeating the exact submission therefore returns the existing job without replanning or probing a provider. Reusing a key for different work fails closed.

## API and CLI contract

The standard surface is:

| Operation | API | CLI |
|---|---|---|
| Submit | `POST /v1/projects/{projectId}/ai-jobs` | `ai-job submit` |
| List | `GET /v1/projects/{projectId}/ai-jobs` | `ai-job list` |
| Show | `GET /v1/projects/{projectId}/ai-jobs/{jobId}` | `ai-job show` |
| Wait | `GET /v1/projects/{projectId}/ai-jobs/{jobId}/wait` | `ai-job wait` |
| Cancel | `POST /v1/projects/{projectId}/ai-jobs/{jobId}/cancel` | `ai-job cancel` |
| Resume | `POST /v1/projects/{projectId}/ai-jobs/{jobId}/resume` | `ai-job resume` |
| Replay | `GET /v1/projects/{projectId}/ai-jobs/{jobId}/replay` | `ai-job replay` |
| Recover interrupted attempts | `POST /v1/projects/{projectId}/ai-jobs/recover` | `ai-job recover` |

`wait` has parity across API and CLI: both return the latest job plus `timedOut`, and neither changes job state.

## UI behavior

The Studio job panel displays kind, state, exact completed/failed/total unit counts, percentage, affected-unit labels, attempt count, and the latest public checkpoint. It permits:

- cancel while queued, retrying, or running;
- resume only from partial, failed, or cancelled;
- inspection of every attempt and checkpoint without exposing private provider bodies;
- access to the final domain result when complete.

The UI must call a job `running` after cancellation is requested until the worker acknowledges it. It must not display Avatar participation unless the separately sealed result contains validated Avatar execution evidence.

## Authority boundary

A completed job means only that its registered handler completed its declared proposal or candidate workflow. It does not imply:

- human acceptance;
- manuscript-head movement;
- canon promotion;
- Card Experience mutation;
- an Avatar identity or action;
- remote provider cancellation.

Those actions remain separate, explicit domain workflows with their own authority and provenance requirements.

## Schemas

- `schemas/ai-job-submit-request.schema.json`
- `schemas/ai-job-action-request.schema.json`
- `schemas/ai-job.schema.json`
- `schemas/ai-job-list.schema.json`
- `schemas/ai-job-replay.schema.json`
- `schemas/ai-job-recovery.schema.json`
