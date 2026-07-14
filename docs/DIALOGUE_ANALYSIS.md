# Dialogue Analysis

`hapa_wisdom_studio/dialogue_analysis.py` provides an isolated, append-only domain for dialogue extraction, speaker candidates, subtext readings, conversational status moves, and incremental Character voice views.

Dialogue analysis is a derived projection. It never edits manuscript text, Story Objects, accepted heads, or canon.

## Contracts

The portable closed contracts are:

- `schemas/dialogue-analysis-batch-command.schema.json`
- `schemas/dialogue-analysis-revision.schema.json`
- `schemas/dialogue-analysis-batch.schema.json`
- `schemas/dialogue-analysis-projection.schema.json`
- `schemas/dialogue-analysis-replay.schema.json`

One batch atomically appends up to 1,000 dialogue revisions. Batches form a project-level parent-ID, parent-record-digest, and parent-projection-digest chain. Each dialogue independently forms a revision chain. Reusing an identical batch ID is idempotent; reusing it for different content fails.

## Exact dialogue evidence

Every dialogue revision contains one designated `utterance` span and may include speaker-attribution, subtext-signal, and status-signal spans. Every span binds:

- project and source-document ID/digest;
- manuscript-version ID/digest;
- chunk ID/digest;
- exact Unicode code-point start/end offsets;
- exact quote and quote digest; and
- a sealed evidence-record digest.

Append, history, projection, and replay slice the quote again from its stored manuscript and verify chunk containment and all digests. A dialogue's source-anchor key is immutable across reanalysis. The same exact utterance anchor cannot create two dialogue identities.

Source quotes and interpretive statements are excluded from central event payloads. Events contain IDs, record digests, incremental deltas, and projection digests.

## Speaker uncertainty and authority

Every current dialogue has at least one visible speaker candidate. Candidate states are:

- `possible`: unresolved and excluded from voice views;
- `excluded`: a human decision retained in history; or
- `confirmed`: one human-confirmed identity, with all alternatives visibly excluded.

Provider-model and deterministic actors may only create `possible` candidates. Their identities, confidence, basis, evidence, truth status, and full execution provenance remain visible. They cannot confirm, exclude, reopen, or change a confirmed identity. A human reanalysis can confirm or reopen attribution by appending a new revision; it never rewrites the earlier decision.

A confirmed identity binds either a project-local Character Story Object or a coreference alias. An alias binding pins:

- alias ID and digest;
- Character binding, if present;
- coreference head resolution ID and record digest; and
- coreference projection digest used for the decision.

At append time, alias bindings must cite the current coreference projection. Historical replay verifies the immutable referenced head and alias identity without requiring the current coreference projection to remain unchanged. This preserves the decision context as coreference evolves.

## Subtext and status moves

Subtext and conversational status moves are interpretations, never source facts. Every claim carries evidence-span IDs, confidence, provenance, and one truth label determined by its actor:

- `human-interpretation`;
- `provider-inference`; or
- `deterministic-signal`.

Status moves additionally identify optional speaker candidates, a bounded status dimension, and a direction such as gain, loss, challenge, yield, equalize, or unclear. Candidate references must resolve inside the same dialogue revision.

## Incremental Character voice views

Only source utterances with a human-confirmed speaker identity contribute to a voice view. Possible machine attribution never enters one.

Each batch persists a delta of added dialogues, revised dialogues, and changed voice keys. Rebuilding the current projection derives, per confirmed identity:

- an incrementing view version and last-updated batch;
- contributing dialogue/revision IDs and exact source-anchor keys;
- pinned coreference bindings;
- utterance and word counts; and
- average utterance length, question count, and exclamation count.

Voice status is explicitly `source-derived-human-confirmed-attribution-not-canon`. Reopening attribution removes the utterance from the prior view and increments that view's version. Later confirmed lines add incrementally without rewriting earlier revisions.

## Storage and replay

The module initializes only its own tables:

- `dialogue_analysis_batches` — immutable batch records;
- `dialogue_analysis_revisions` — immutable dialogue revisions and anchor index;
- `dialogue_analysis_streams` — rebuildable project head and projection digest.

Triggers reject updates/deletes on batches and revisions, stream deletion, and stream-identity changes. `replay(project_id)` verifies version chains, exact source spans, speaker authority, coreference references, and projection-head health without repairing or mutating anything.

## Integration hooks still required

The release-frozen shared surfaces were intentionally not changed. Product integration should:

1. Instantiate `DialogueAnalysisStore`, injecting the shared `CharacterCoreferenceStore`.
2. Add authenticated API endpoints for append, history, projection, and replay; construct actor/provider provenance from trusted runtime context.
3. Add CLI parity with optimistic parent IDs/digests and machine-readable output.
4. Register the five schemas and three tables in node metadata, backup/recovery, diagnostics, and capability manifests.
5. Route deterministic quote scanning and provider dialogue analysis to `possible` candidates only; require an explicit human control for confirm, exclude, and reopen.
6. Add UI views for exact-source dialogue, candidate uncertainty, subtext/status overlays, attribution history, incremental Character voice metrics, and pinned coreference context.
7. Paginate current-dialogue projections for novel-scale UI/API use while retaining atomic batches and complete history.

Until these hooks land, Python callers can use the fully persistent domain store directly, but it is not exposed through the standard UI/API/CLI or guaranteed to be included in central backups.

## Focused verification

`tests/test_dialogue_analysis.py` covers exact source replay, visible machine uncertainty, human confirmation/reopen, incremental voice views, nonhuman authority rejection, pinned coreference digests, truth-labeled subtext/status moves, idempotency, optimistic concurrency, append-only triggers, replay drift, closed schemas, and preservation of manuscript/Story Object state.
