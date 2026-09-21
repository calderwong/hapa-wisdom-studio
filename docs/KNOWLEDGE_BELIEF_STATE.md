# Knowledge and Belief State

The knowledge and belief state models who has access to which narrative claims, what kind of access is asserted, and when that assertion is effective. It supports continuity work, point-of-view auditing, secrets, explicitly authored deception, memory, and structural dramatic-irony queries without treating any of those records as mind-reading or canon.

## Authority and ownership

Wisdom Studio is the origin writer for these candidate state revisions and their conflict-ticket reviews. Hapa Lore may later receive explicitly approved artifacts as a downstream archive; this module performs no Hapa Lore write.

The model is a non-canon analysis plane. It never mutates Character Story Objects, character coreference, the temporal model, manuscript text, the accepted manuscript head, or canon. Ticket review changes only a ticket-status projection. The full authority object is sealed into every revision and query result.

The truth boundary is deliberate:

> This model records attributed narrative claims about access, belief, memory, secrecy, and explicitly human-authored deceptive intent. It does not read minds, infer empathy, detect lies, establish canon, or alter Character objects, coreference, temporal history, manuscript text, or the accepted head.

## Exact character identity

A character or focalizer is never identified by a loose display name. Each `identityBinding` is built from the current replayed Character Coreference projection and records:

- the coreference projection digest;
- the exact head resolution ID and record digest;
- the complete alias cluster or one explicit singleton alias;
- all bound Character Story Object IDs;
- the canonical alias selection and cluster ID;
- a status that remains explicitly `not-canon`;
- a binding digest.

Append re-derives every identity binding from coreference history. A later merge, separation, deferral, or reversal makes an old input binding stale and the append fails closed. Historical knowledge-state revisions retain the exact identity projection they used; replay does not reinterpret them through newer coreference.

## Exact narrative time

Every model revision binds one immutable temporal model revision by model/revision IDs, record digest, temporal-index digest, semantic version, manuscript identity, and a digest of its non-canon temporal authority.

Every access state also binds one temporal point:

- exact temporal revision and record digest;
- event ID, event digest, and story ordinal;
- optional discourse occurrence ID, digest, and discourse ordinal;
- exact hierarchy units that present the occurrence;
- exact temporal source bindings.

Character state uses **story order**. Narrator, focalizer, and reader state uses **discourse order** and therefore requires a concrete occurrence. This distinction is essential around flashback and repeated presentation: the reader may learn something late in discourse that a character knew earlier in story chronology.

Queries accept an exact event, occurrence, or hierarchy-unit ID. A hierarchy unit that maps to more than one occurrence is rejected as ambiguous so the caller must choose the occurrence explicitly.

## Claims, evidence, and provenance

A claim is a bounded proposition with a stable key, claim type, confidence, evidence status, truth status, exact source-binding IDs, provenance, and digest. Supported, contradicted, conflicting, unknown, human-stipulated, and provider-hypothesis states remain distinct. None silently becomes canon.

Provenance records the actor and method plus exact invocation, provider, model, adapter, and prompt identities and versions when they exist. A provider-model record requires an invocation, provider version, and model version. Every provenance object says:

- `truthBoundary: narrative-epistemic-claim-not-canon`;
- `empathyInferenceClaimed: false`;
- `lieDetectionClaimed: false`.

Claims and access states may cite only source bindings present in the exact temporal model revision. Unknown, stale, invented, or cross-project evidence fails before any knowledge-state write.

## Perspectives and state kinds

Four perspective kinds are separate and queryable:

- `narrator` — what the narration makes available;
- `focalizer` — access explicitly attributed to the current focalizing identity;
- `character` — story-world state attributed to a bound character identity;
- `reader` — what the modeled reader has been given in discourse.

Five state kinds use closed status vocabularies:

- `knowledge`: `knows` or `unaware`;
- `belief`: `believes`, `suspects`, `doubts`, or `denies`;
- `memory`: `remembers` or `forgotten`;
- `secret`: `withholds`;
- `lie`: `communicates-as-true`.

Secret and lie state must be attributed to a character. Memory must be attributed to a character or focalizer identity. A lie state is never model detection: it is permitted only with a human provenance record and the literal attestation `explicit-human-authored-deception-not-detection`. Provider, agent, or deterministic output cannot make that claim.

Each access state carries its own assertion status, confidence, sources, provenance, temporal point, and digest. This allows a source-supported claim to coexist with a merely hypothesized belief attribution without collapsing the two truth layers.

## Point-of-view and dramatic irony

`state_at` projects the latest state for each perspective/claim/kind key at an exact narrative point. It applies story-order cutoff to character records and discourse-order cutoff to narrator, focalizer, and reader records.

`dramatic_irony` compares one explicit reader perspective with one explicit focalizer perspective at an occurrence or scene. It returns a structural access-gap candidate only when the reader has an explicit `knows`/`remembers` state and the focalizer explicitly has `unaware`, `forgotten`, or `denies` state for the same claim.

The result always says:

- `literaryEffectAsserted: false`;
- `empathyInferred: false`;
- `lieDetectionPerformed: false`;
- `classification: structural-access-gap-candidate-not-literary-judgment`.

This is a continuity and craft query, not a claim that readers actually feel irony.

## Contradictions and review tickets

Deterministic compilation creates immutable review tickets for:

- incompatible states for the same perspective, claim, kind, and temporal point;
- attributed knowledge or memory of a contradicted/conflicting claim;
- `forgotten` without an earlier `knows` or `remembers` state;
- `knows` followed by `unaware` without explicit forgetting;
- withholding a secret while explicitly unaware of that claim;
- claims or access states that cite a temporal source marked conflicting.

Tickets contain only structured IDs, source IDs, and observation codes. They bind the exact model revision, begin open, require human review, route to `human:creative-director`, and disallow automatic resolution.

Reviews are a separate append-only chain. Only `human` or `human:*` actors may acknowledge, resolve, dismiss, or reopen. Every review binds the exact ticket and model record digests. A resolved ticket is not story truth and does not rewrite the model; any corrected state must arrive as a new attributed model revision.

## Append-only versioning and replay

The module owns four isolated tables:

- `knowledge_state_models` — immutable model identity;
- `knowledge_state_revisions` — immutable linear revision history;
- `knowledge_state_conflict_tickets` — immutable compiler findings;
- `knowledge_state_ticket_reviews` — immutable human review history.

Database triggers reject every update and delete. A current model or ticket status is a read projection over immutable rows.

The first revision is exactly `1.0.0` / `initial`. Later revisions bind the exact parent ID and record digest and increment one semantic-version component according to `patch`, `minor`, or `major`. Request IDs and idempotency keys are unique within a model. An identical idempotent replay returns the original record; digest drift or a stale parent fails closed.

Replay verifies the complete parent and semantic-version chain, revalidates every closed contract and digest, deterministically rebuilds indices and conflict tickets, and performs zero writes. Historical identity bindings are not reinterpreted through current coreference during replay; their recorded projection and head digests are the historical evidence.

## Closed contracts

The portable contracts are:

- `schemas/knowledge-belief-state-append-request.schema.json`
- `schemas/knowledge-belief-state-revision.schema.json`
- `schemas/knowledge-state-conflict-ticket.schema.json`
- `schemas/knowledge-state-ticket-review-request.schema.json`
- `schemas/knowledge-state-ticket-review.schema.json`
- `schemas/knowledge-state-projection.schema.json`
- `schemas/dramatic-irony-query.schema.json`
- `schemas/knowledge-belief-state-replay.schema.json`

All roots and object definitions reject additional properties. Runtime validation additionally enforces cross-record identity, graph, project, source, temporal, authority, and digest invariants.

## Studio read surface

The authenticated Studio now exposes read-only project-scoped list, model, history, point-in-time state, dramatic-irony, ticket, and replay routes under `/v1/projects/{projectId}/knowledge-models`. Query contracts are closed, reads require an empty body, cross-project identifiers fail as unknown, and every mutation route is absent.

The Story World **POV / knowledge** workspace uses those routes to render a table-first claim-by-perspective matrix at one exact occurrence or hierarchy unit. Narrator, focalizer, character, and reader are separate columns. Missing records render as **No recorded state**, not unaware. Exact temporal source bindings validate against the current manuscript/hierarchy digests before a source jump.

Narrator/focalizer and reader/focalizer comparisons are structural evidence-backed attention candidates only. Explicit `withholds` records are visibly protected, and human-attested deceptive intent remains distinct from automated lie detection. Conflict tickets are inspectable but cannot be reviewed or resolved from this read-only surface. Replay proves the immutable revision chain with zero writes.

Write adapters must still call `KnowledgeBeliefStateService`. They must not bypass the sealed builders, silently rewrite identity/time bindings, treat ticket review as story truth, infer deceptive intent, claim empathy, or move the accepted head.

## Deliberate limitations

- The module stores attributed narrative state, not psychological fact.
- Structural dramatic-irony candidates do not establish reader response or literary success.
- Lie state requires explicit human-authored intent; contradiction or falsehood alone is insufficient.
- Studio HTTP and web surfaces are read-only; append and review remain service/CLI integration work.
- Corrections append a new model revision; they never edit historical state.
