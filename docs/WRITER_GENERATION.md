# Bounded Writer generation

Hapa Wisdom Studio can ask a currently verified provider model to implement an accepted Wisdom Card revision plan inside the exact prose spans selected by a current Patch Preview. It returns one to three inert peer branches. It never silently applies, merges, accepts, or promotes a variant.

## What is genuinely implemented

- The selected provider must pass the distinct `wisdom.writer.generate-bounded-variants@1.0.0` canary for the exact current provider, model, adapter, and prompt template.
- The source Revision Transaction and its proposal must already have an explicit human acceptance decision and a valid separation-of-duty chain.
- The transaction must bind the current accepted manuscript head and authorize both `branch` and `modular-patch`.
- The selected Patch Preview revision must be its current immutable tail, bind the current accepted head, select at least one prose span, and select no story-state operation.
- Every protected invariant from the transaction must be bound once, in the original order, to one or more exact accepted-manuscript quotes outside editable span interiors. Intentional ambiguities use the same exact-anchor contract.
- The provider sees sealed Card guidance, numbered editable slots, bounded neighboring context, and guard anchors. It cannot choose trusted IDs, offsets, digests, authority, or destinations.
- Trusted code reconstructs every candidate from the immutable accepted base, proves every outside-span region unchanged, rejects no-op or duplicate variants, replays every verbatim guard, and creates one peer BranchDiff per alternative.
- The provider invocation is sealed before branch materialization. Deterministic identities make an interrupted run visible and resumable without invoking the provider again.

Mechanical guard preservation is not semantic certification. Literary quality, continuity, protected-invariant meaning, and ambiguity preservation remain `pending-independent-evaluation` until a separate reviewer evaluates them.

## Participant truth

The exact provider and model appear as `implementationParticipant` with `participantType: provider-model`. `avatarParticipation` is `not-invoked`. A provider model does not become a Hapa Avatar because it generated prose; Avatar participation requires a separate hardened executor-proof record.

The API derives the requester as `requester:authenticated-api`; the CLI derives `requester:cli`. Supplying `actorId` through the Writer API is forbidden.

## Studio workflow

1. Run genuine Card evaluation and have a human accept the bounded revision plan.
2. Create a proposal BranchDiff and its exact Patch Preview.
3. In **Changes → Generate bounded prose alternatives**, choose the accepted Card plan and Patch Preview.
4. Load exact boundaries. The Studio shows every editable span and any reason generation is blocked.
5. Paste one exact, unique manuscript quote for every protected invariant. Add optional intentional ambiguity descriptions and quotes.
6. Choose one to three alternatives and generate.
7. Inspect each proposal branch in Revision Control. Independent review and a fresh explicit human accepted-head decision remain separate operations.

The browser converts JavaScript string positions to Unicode code-point offsets before hashing anchors, matching the server's offset contract. Repeated quotes require a longer unique quotation; quotes that overlap editable span interiors fail before provider invocation.

## API

All routes are project-scoped, authenticated, reject unknown or repeated query fields, and return closed JSON contracts.

```text
GET  /v1/projects/{projectId}/writer-generation-template
     ?revisionTransactionId=...
     &acceptedProposalId=...
     &patchPreviewProposalId=...
     &patchPreviewRevisionId=...

POST /v1/projects/{projectId}/writer-generations
GET  /v1/projects/{projectId}/writer-generations
GET  /v1/projects/{projectId}/writer-generations/{generationId}
GET  /v1/projects/{projectId}/writer-generations/{generationId}/replay
GET  /v1/projects/{projectId}/writer-generations/recover
```

The template returns authoritative head/preview bindings, selected prose permissions, protected invariants, and eligibility facts. The POST body uses `hapa.writer-generation-command.v1`; no actor field is accepted.

## CLI

```text
hapa-wisdom writer-generation template PROJECT TRANSACTION ACCEPTED_PROPOSAL PREVIEW PREVIEW_REVISION
hapa-wisdom writer-generation generate PROJECT COMMAND.json [--verify-provider]
hapa-wisdom writer-generation list PROJECT
hapa-wisdom writer-generation show PROJECT GENERATION
hapa-wisdom writer-generation replay PROJECT GENERATION
hapa-wisdom writer-generation recover PROJECT
```

`--verify-provider` runs the selected provider's exact Writer canary immediately before generation. Without it, generation still requires an already-current Writer verification and fails closed if that verification is absent, expired, or drifted.

## Command shape

Use the template bindings verbatim. Guard anchors use Unicode code-point offsets and SHA-256 of the exact quote.

```json
{
  "schemaVersion": "hapa.writer-generation-command.v1",
  "generationId": "writer-generation-example-1",
  "requestId": "writer-request-example-1",
  "idempotencyKey": "writer-idempotency-example-1",
  "revisionTransactionId": "revision-...",
  "acceptedProposalId": "proposal-...",
  "patchPreviewProposalId": "preview-...",
  "patchPreviewRevisionId": "preview-revision-...",
  "expectedPatchPreviewRecordDigest": "<64 lowercase hex>",
  "expectedHeadVersionId": "msv-...",
  "expectedHeadDigest": "<64 lowercase hex>",
  "generationOperation": "modular-patch",
  "variantCount": 2,
  "intent": "Increase pressure without resolving the protagonist's silence.",
  "invariantBindings": [
    {
      "guardId": "invariant-red-scarf",
      "statement": "The protagonist keeps the red scarf.",
      "anchors": [
        {
          "startOffset": 15,
          "endOffset": 42,
          "exactText": "Mara wears a red scarf.",
          "textDigest": "<sha256 of exactText>"
        }
      ]
    }
  ],
  "intentionalAmbiguities": []
}
```

## Append-only custody and recovery

`writer_generation_runs`, `writer_generation_variants`, and `writer_generation_completions` reject update and delete operations at the database layer. Events contain identities, digests, counts, and authority outcomes—not accepted or generated prose bodies.

Replay checks command, provider request, invocation, run and variant seals, BranchDiff replay, candidate artifact digests, unchanged regions, completion bindings, and expected variant count. Recovery is read-only and reports incomplete or invalid runs. Retrying the same incomplete command resumes deterministic materialization from the sealed invocation; retrying a complete command is an idempotent read and does not call the provider.

## Published schemas

- `schemas/writer-generation-command.schema.json`
- `schemas/writer-generation-request.schema.json`
- `schemas/writer-generation-provider-result.schema.json`
- `schemas/writer-generation-provider-invocation.schema.json`
- `schemas/writer-generation-variant.schema.json`
- `schemas/writer-generation-replay.schema.json`
- `schemas/writer-generation-recovery.schema.json`

Every object in these schemas is closed with `additionalProperties: false`.
