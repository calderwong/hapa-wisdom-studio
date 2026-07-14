# Mode Orchestrator

The Mode Orchestrator gives the Writer's Studio six explicit creative-work contracts without turning a mode label into hidden authority. It records an immutable receipt only after the selected domain workflow returns, while the underlying Card, Storyboard, Writer Generation, and Partial Merge stores retain their own detailed lineage and recovery records.

Readiness is reported at `operations.modeOrchestration.contracts` by both
`GET /v1/readiness` and `hapa-wisdom-studio readiness`. This map is intentionally
separate from the legacy generic analysis `modes` map. Recommend and Update are
deterministic projections over exact sealed inputs; Enhance, Storyboard, and Generate
follow their own Writer or Storyboard canary instead of inheriting general provider
readiness.

## Six contracts

| Mode | Required source | Output | Forbidden authority |
| --- | --- | --- | --- |
| `evaluate` | A closed Card-analysis request | Card protocol findings, an analysis run, and a proposed Revision Transaction | Prose generation, rewrite, merge, apply, accepted-head change, or canon change |
| `recommend` | One exact `evaluate` analysis run | A bounded projection of the sealed Card actions and success gates | Provider invocation, prose generation, rewrite, merge, apply, accepted-head change, or canon change |
| `enhance` | One exact `evaluate` run plus a Writer Generation command bound to that run's accepted transaction and proposal | Inert peer-branch prose variants for the exact Patch Preview spans | Unrelated editing, merge, apply, accepted-head change, or canon change |
| `storyboard` | Exact source units, candidate revisions, and sealed Card protocol runs | Separate proposed Storyboard, Scene Card, and Beat artifacts | Manuscript rewrite, alternative collapse, accepted-head change, or canon change |
| `generate` | One accepted Card transaction and exact current Patch Preview through a Writer Generation command | Inert peer-branch prose variants | Merge, apply, accepted-head change, canon change, or Avatar claim |
| `update` | An exact Patch Preview proposal ID, revision ID, record digest, and matching Partial Merge request | An append-only, inert human partial-update selection | Implicit target choice, prose generation, merge, apply, accepted-head change, or canon change |

`generate` is deliberately not a merge shortcut. `update` is deliberately not an instruction such as “update the protagonist”; its target must be the exact immutable Patch Preview revision being selected. A later authenticated human accepted-head decision remains a separate workflow.

## Closed command

Every surface closes its ergonomic input into `hapa.mode-orchestration-command.v1`:

```json
{
  "schemaVersion": "hapa.mode-orchestration-command.v1",
  "runId": "mode-run-4e2d5f9f8af64f90f9c53b2e",
  "projectId": "project-example",
  "mode": "recommend",
  "idempotencyKey": "recommend-12",
  "input": {
    "evaluationRunId": "run-example"
  }
}
```

The six `input` objects are mutually exclusive. Unsupported or cross-mode fields fail before dispatch. API and CLI callers may omit `schemaVersion`, `runId`, and `projectId`; the route or CLI project supplies the project, and `runId` is deterministically derived from the project plus idempotency key.

### Evaluate

```json
{
  "analysisRequest": {
    "projectId": "project-example",
    "mode": "evaluate",
    "executionPath": "verified-provider",
    "writing": "Exact bounded writing…",
    "context": "What the writer is trying to accomplish…",
    "unitType": "scene",
    "evaluationUnitId": "scene-12",
    "protectedInvariants": ["The protagonist still refuses the offer."]
  }
}
```

The nested request has an explicit allowlist. A different mode, a Writer command, replacement text, or actor identity is rejected. The Orchestrator forces `mode: evaluate` before the Card engine runs.

### Recommend

```json
{"evaluationRunId":"run-example"}
```

Recommend performs no new literary inference. It projects the already sealed Card protocol records, bounded actions, protected invariants, and validation gates from the exact Evaluate run. This keeps “a recommendation from the Cards” distinct from both prose generation and a human decision.

### Enhance

```json
{
  "evaluationRunId": "run-example",
  "generationCommand": {"schemaVersion":"hapa.writer-generation-command.v1"},
  "allowTest": false
}
```

The complete Writer Generation command is defined by `writer-generation-command.schema.json`. Enhance additionally proves that its transaction and accepted proposal are the ones produced by the specified Evaluate run. The Writer store then verifies exact spans, Patch Preview and accepted-head digests, Card lineage, guards, provider canary, and inert output authority.

### Storyboard

```json
{
  "generationKey": "chapter-3-options",
  "sourceUnitIds": ["chapter-3"],
  "semanticCandidateRevisionIds": ["candidate-revision-21"],
  "cardProtocolRunIds": ["card-run-8"],
  "allowTest": false
}
```

At least one exact source unit and one sealed Card protocol run are required. Candidate revisions may be empty when the source and Card findings are otherwise sufficient. The Storyboard generator retains its own evidence, alternative, and proposal-only checks.

### Generate

```json
{
  "generationCommand": {"schemaVersion":"hapa.writer-generation-command.v1"},
  "allowTest": false
}
```

Generate delegates only to Writer Generation. Its returned authority must explicitly state `mergeAllowed: false`, `applyAllowed: false`, and `acceptedHeadMutationPerformed: false`; otherwise the Orchestrator rejects the result.

### Update

```json
{
  "target": {
    "targetKind": "patch-preview-revision",
    "targetId": "preview-proposal-17",
    "targetRevisionId": "preview-revision-22",
    "targetDigest": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
  },
  "partialMergeRequest": {"schemaVersion":"hapa.partial-merge-create-request.v1"}
}
```

The target ID, revision ID, and digest must exactly equal `previewProposalId`, `expectedPreviewRevisionId`, and `expectedPreviewRecordDigest` inside the complete Partial Merge request. The Partial Merge store independently verifies the branch, diff, preview, accepted-head, selection, and follow-up bindings.

## Receipt, replay, recovery, and idempotency

The immutable receipt is `hapa.mode-orchestration-run.v1`. It binds:

- the command digest;
- the selected mode and exact authority document;
- a sealed `hapa.mode-execution-result.v1` with typed primary and supporting references;
- the authenticated actor identity supplied by the surface, never by request JSON;
- the receipt digest and a body-free lineage event.

`(projectId, idempotencyKey)` is unique. An exact retry returns the same receipt without redispatching. Reusing the key for different work fails with `mode_idempotency_conflict`.

Receipts are inserted atomically only after the domain workflow returns, so there is no half-written Mode receipt to resume. `replay` recomputes the command, result, and receipt digests without mutation. `recover` audits every receipt and reports invalid IDs; it never repairs or rewrites history. The domain stores own recovery of their detailed work:

- Writer Generation: variants, completion, replay, and recovery;
- Storyboard Generation and Storyboard Store: generation and artifact lineage;
- Partial Merge: selection revisions, replay, and recovery;
- Card evaluation: analysis, Card protocol records, proposals, and Card Experience.

## API

```text
POST /v1/projects/{projectId}/mode-runs
GET  /v1/projects/{projectId}/mode-runs?mode=evaluate
GET  /v1/projects/{projectId}/mode-runs/{runId}
GET  /v1/projects/{projectId}/mode-runs/{runId}/replay
GET  /v1/projects/{projectId}/mode-runs/recover
```

`POST` returns `201` for a new receipt and `200` for an exact idempotent replay. All query contracts are closed. A run from another project is returned as not found.

## CLI

```text
hapa-wisdom mode run PROJECT MODE IDEMPOTENCY_KEY INPUT_JSON_OR_FILE
hapa-wisdom mode list PROJECT [--mode MODE]
hapa-wisdom mode show PROJECT RUN_ID
hapa-wisdom mode replay PROJECT RUN_ID
hapa-wisdom mode recover PROJECT
```

Provider-backed Evaluate, Enhance, Storyboard, and Generate can add `--verify-provider`. Recommend and Update reject that flag because neither invokes a provider.

## Standard UI

Mode Studio presents the six contracts as separate choices rather than one ambiguous prompt. It shows the authority boundary before submission, accepts the exact mode-specific JSON input, records the idempotency key, and renders immutable receipts with their primary result reference, disposition, digest, and replay status. Existing Card Lab, Storyboard, Changes, and Writer Generation workbenches remain the richer editors for building the exact input records.

## Schemas

- `mode-orchestration-command.schema.json`
- `mode-orchestration-result.schema.json`
- `mode-orchestration-run.schema.json`
- `mode-orchestration-replay.schema.json`
- `mode-orchestration-recovery.schema.json`

These schemas are registered in the node manifest. The runtime validators remain authoritative and additionally enforce cross-record lineage, target equality, current-head stability, exact mode authority, and sealed digests.
