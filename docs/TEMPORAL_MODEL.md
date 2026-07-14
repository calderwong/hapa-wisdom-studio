# Temporal Model

The temporal model gives Wisdom Studio two independent, durable views of narrative time:

- **story chronology** records when events happen in the story world;
- **discourse order** records when and how the manuscript presents those events.

The model is an append-only analysis layer. It can identify and route temporal uncertainty, but it cannot alter manuscript text, the accepted manuscript head, or canon. A human may review a conflict ticket; that review changes only the ticket's read projection.

## Ownership and authority

Wisdom Studio is the origin writer for temporal model revisions and temporal conflict reviews. Hapa Lore may later consume approved artifacts as a downstream subscriber or archive, but this store does not write to Hapa Lore.

Every request and stored revision carries the closed authority declaration:

```json
{
  "layer": "temporal-analysis-candidate",
  "canonStatus": "not-canon",
  "canonMutationRequested": false,
  "canonMutationPerformed": false,
  "acceptedHeadMutationRequested": false,
  "acceptedHeadMutationPerformed": false,
  "ticketReviewMayMutateTemporalModel": false,
  "promotionAllowed": false
}
```

Conflict tickets and reviews use a narrower authority contract: they are ticket-only, do not establish story truth, and cannot mutate the model, canon, or accepted head.

## Two temporal axes

### Story chronology

A story event has:

- an immutable event ID and stable key;
- optional Story Object references;
- a story position with an ordinal, optional calendar time, and precision;
- a story duration (`exact`, `bounded`, `approximate`, or `unknown`);
- a frequency declaration and a separate repetition declaration;
- exact source bindings and an explicit truth status.

Story relations make `before`, `after`, `simultaneous`, `overlaps`, `contains`, `during`, and `unknown` explicit. Story ordinals are an order projection, not a replacement for relations.

### Discourse order

A discourse occurrence points to one story event while recording:

- its independent discourse ordinal;
- its presentation mode (`scene`, `summary`, `pause`, `recap`, `iterative-summary`, or `atemporal`);
- a displacement (`none`, `flashback`, `flashforward`, or `ambiguous`);
- the exact reference occurrence for a flashback or flashforward;
- the hierarchy units that present it;
- its discourse duration, source bindings, and truth status.

A discourse transition makes continuity, ellipsis, scene break, summary gap, or uncertainty explicit. Ellipses include an omitted-duration record rather than hiding the gap in UI-only state.

The derived temporal index preserves both orders and includes event-to-occurrence mappings plus counts for flashbacks, flashforwards, ellipses, repetition declarations, known durations, and explicit frequencies.

## Duration, frequency, and repetition

Duration is a closed value object with a kind, minimum, maximum, unit, exact sources, and digest. Unknown durations must have null bounds and the `unknown` unit. Known durations require non-negative bounds and a concrete unit.

Frequency and repetition are deliberately separate:

- `frequencyMode` describes occurrence behavior in the story world;
- `repetitionMode` describes repeated or iterative presentation semantics;
- story-occurrence and discourse-presentation counts make count assumptions inspectable.

This separation lets the compiler distinguish one event told twice from many similar events summarized once.

## Exact sources and provenance

Temporal elements never cite free-floating prose. They cite sealed source bindings of one of two kinds:

1. `hierarchy-unit-source` binds the exact project, manuscript version and digest, hierarchy manifest and projection digest, hierarchy unit and unit digest, plus the manifest actor/parser provenance.
2. `semantic-distillation-candidate` binds a stored immutable `chronology` candidate revision, payload digest, batch request, provider/model/adapter/prompt versions, and the current immutable human-review tail.

Append re-derives every source binding from its origin tables and rejects stale, invented, cross-project, or orphaned evidence before writing. Every occurrence must include the hierarchy unit behind each cited source. Provider participation is claimed only through exact stored provider provenance. The compiler contract defaults `avatarParticipationClaimed` to `false`; an adapter must never infer an avatar merely from an actor label.

Source text is not copied into temporal model or ticket records. IDs and cryptographic digests preserve traceability without duplicating novel-length prose.

## Conflict tickets

Deterministic compilation creates immutable, reviewable tickets for:

- chronology cycles and relation/order contradictions;
- story-order or discourse-order collisions;
- invalid or unverifiable flashback and flashforward direction;
- backward jumps with no displacement declaration;
- frequency-count and repetition declaration conflicts;
- ellipsis endpoint, duration, and implicit-gap conflicts;
- duration/order contradictions;
- temporal elements supported by conflicting evidence.

A ticket contains structured IDs and observation codes, binds the exact model revision, starts `open`, requires review, routes to `human:creative-director`, and forbids automatic resolution. Its deterministic ID is derived from the model, revision, conflict type, and facts.

Ticket reviews are a separate append-only chain. Only explicit `human` or `human:*` actors may acknowledge, resolve, dismiss, or reopen a ticket. Each review binds the exact ticket digest and model revision digest. Status is replayed as a projection; neither the ticket row nor the model revision is updated.

## Append-only revision protocol

The store creates four isolated tables:

- `temporal_models` — immutable model identity;
- `temporal_model_revisions` — immutable linear model history;
- `temporal_conflict_tickets` — immutable compilation findings;
- `temporal_conflict_ticket_reviews` — immutable human review history.

Database triggers reject every update and delete. Current model and ticket state are projections over append-only rows.

Model revision rules:

- the root is `1.0.0` with change class `initial` and no parent;
- subsequent revisions bind the exact parent ID and record digest;
- `patch`, `minor`, and `major` increment exactly one semantic-version component;
- request IDs and idempotency keys are unique within a model;
- replay with an identical key and request digest returns the original result;
- stale parents and idempotency drift fail closed;
- every request, revision, ticket, review, index, and replay result is sealed by digest.

Replay verifies the stored digest chain, semantic versions, deterministic rebuild, and separate ticket rows while performing zero writes. It intentionally does not revalidate historical revisions against a newer hierarchy projection: a historical revision remains bound to the projection that existed when it was accepted.

## Closed contracts

The versioned JSON Schemas are:

- `schemas/temporal-model-append-request.schema.json`
- `schemas/temporal-model-revision.schema.json`
- `schemas/temporal-conflict-ticket.schema.json`
- `schemas/temporal-ticket-review-request.schema.json`
- `schemas/temporal-ticket-review.schema.json`
- `schemas/temporal-model-replay.schema.json`

All roots and object definitions reject additional properties. The Python validators also enforce set equality, semantic invariants, digest integrity, source ownership, graph endpoints, and authority boundaries that cannot be expressed completely in JSON Schema.

## Deliberate integration boundary

This implementation is intentionally isolated from shared application files. A later integration pass should add:

1. server adapters for append/get/list/history/replay, ticket list/get, and ticket review;
2. matching CLI commands and non-technical error rendering;
3. manifest capability/interface declarations for the temporal plane and six schemas;
4. database diagnostic counts for the four new tables;
5. a dual-axis Story World timeline plus conflict-ticket review UI;
6. an orchestration bridge that converts stored chronology candidates into exact candidate source bindings;
7. rebase/migration UX when a newer hierarchy projection supersedes the source projection;
8. links from the main README, architecture guide, and API/CLI/UI reference.

Those adapters must call `TemporalModelService`; they must not bypass sealed builders, mutate temporal rows, promote ticket review to story truth, or claim avatar/provider participation without exact provenance.

## Current limitations

- The module is a storage and reasoning foundation; no HTTP, CLI, or web route is registered in this isolated pass.
- Calendar arithmetic across mixed calendars and units is not inferred. Unknown or incompatible durations remain explicit.
- Conflict resolution does not rewrite a model. A resolved ticket informs a later, separately attributed model revision.
- Temporal analysis does not write manuscript prose or Story Objects and does not move the accepted head.
