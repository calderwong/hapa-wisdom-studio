# Continuity Engine

The Continuity Engine is the append-only defect and resolution layer for narrative state. It compares explicit, evidence-bound assertions across story time; creates reviewable tickets for canon, inventory, injury, ability, relationship, knowledge, timeline, place/travel, and world-rule drift; and projects human-approved fixes into a separate dependent-state overlay.

It never edits prose, declares canon, promotes a semantic candidate, moves the accepted manuscript head, or mutates character coreference, temporal, knowledge, world-system, hierarchy, or Story Object records.

## Authority boundary

The engine owns only:

- immutable continuity model identities and revisions;
- deterministic continuity finding tickets;
- append-only human ticket review chains;
- append-only dependent-state updates; and
- read-only projections, replay, and recovery audits.

An assertion using `human-canon-reference` must carry a matching human attestation. That attestation says the project treats the assertion as a canon reference; it is not a canon write by this engine. Source observations and semantic candidates remain explicitly non-canon.

Every record seals its authority statement. Runtime validators reject claims of canon promotion, manuscript mutation, upstream mutation, automatic resolution, or invented Avatar participation.

## Exact upstream binding bundle

Each revision binds one accepted project/manuscript source and the exact immutable versions used to reason about it:

- project record and constitution digests;
- accepted manuscript and source-document digests;
- hierarchy manifest, projection, and unit count;
- character-coreference projection and head digests;
- temporal model, revision, record, and index digests;
- knowledge/belief model, revision, record, and index digests;
- world-system model, revision, record, and index digests;
- current Story Object projection digest; and
- every semantic-candidate revision, payload, source unit, review tail, provider, model, adapter, prompt, request, actor, and timestamp.

The store rebuilds the bundle, every source span, every upstream item reference, and every temporal point before append. Any drift fails before a continuity row or event is written.

## Continuity assertion model

An assertion has a stable state key, domain, subject, optional related identity, predicate, typed value, effective story/discourse point, optional end point, certainty, intended-change marker, exact upstream references, exact source spans, confidence, and sealed provenance.

Supported domains are:

| Domain | Typical state | Dependent overlay effects |
| --- | --- | --- |
| inventory | possession, quantity, availability | action eligibility, scene blocking |
| injury | condition, severity, recovery | ability, action eligibility, inventory |
| ability | capability, limitation | action eligibility, scene blocking |
| relationship | alliance, trust, kinship, conflict | dialogue, knowledge, motivation |
| knowledge | knows, believes, withholds, forgets | decision, dialogue, dramatic irony |
| timeline | order, duration, occurrence | all continuity domains, scene order |
| place | character/object location | scene location, travel, timeline |
| travel | route, transit, arrival | place, scene location, timeline |
| world-rule | governing constraint or affordance | inventory, plot, world system |

Values are closed, typed records: text, number, boolean, reference, reference set, range, status, or unknown. Reference values must resolve to exact refs in the same binding bundle.

Knowledge assertions must cite a bound knowledge claim or access state. Timeline assertions must cite a temporal event or occurrence. World-rule assertions must cite a world object, claim, or edge. At least one assertion per append preserves exact semantic-candidate lineage.

## Deterministic finding classes

Consecutive values for the same state key are compared in story order.

- `contradiction` means both observations are sufficiently certain and no intentional transition was declared.
- `uncertainty` means at least one observation is a candidate, is uncertain/unknown, or has confidence below the engine threshold.
- `intentional-change` means an assertion explicitly declares an authored transition.

An explicit travel assertion that cites both place references and falls between the two place observations explains the movement, so the place change is not emitted as a defect. Travel assertions can still have their own drift findings.

Finding identity is deterministic from the model, revision, finding class, domain, and assertion pair. Every finding includes:

- both immutable assertion IDs;
- at least two complete source-span citations;
- at least one earlier/later conflicting-span pair;
- severity based on the affected domain and finding class;
- subject, relationship, time, hierarchy, and dependent-state impact;
- a human review route; and
- an explicit prohibition on automatic resolution.

## Human review and dependent-state updates

Review chains use optimistic parent ID/digest checks and are append-only. Supported decisions are confirm defect, accept intentional change, accept fix, mark uncertain, dismiss, defer, and reopen.

Only these decisions carry a resolution:

- `accept-intentional-change` requires `intentional-change`;
- `accept-fix` requires `retain-earlier`, `retain-later`, or `replacement`; and
- `mark-uncertain` requires an `unknown` value.

A resolution must cite the exact ticket assertions and ticket spans, target the ticket state key, bind one conflicting temporal point, and list every dependent state declared by the ticket impact. Only a `human:*` actor can append it.

An accepted resolution appends a `continuity-dependent-state-update`. The state projection applies the resolved value to the target key and invalidates namespaced dependent keys with an explicit unknown value, such as `state/inventory-key::dependent::action-eligibility`, so downstream reasoning must recompute them instead of inheriting an inventory value as if it were an ability value. The upstream assertion, ticket, model revision, canon, prose, head, and all source models remain byte-for-byte unchanged. Reopening a ticket makes its last accepted update inactive in the current projection without deleting history; a later resolution can append a new update.

## Persistence and recovery

The module creates five isolated tables:

- `continuity_models`
- `continuity_revisions`
- `continuity_defect_tickets`
- `continuity_ticket_reviews`
- `continuity_dependent_state_updates`

Update and delete triggers protect every table. Model revisions use strict semantic version chains, optimistic parent digests, request IDs, and idempotency keys.

`replay(project_id, model_id)` validates every stored record, recomputes findings and indexes, verifies parent/version chains, and reports zero ledger writes. It deliberately does not rebind to the current upstream head; historical replay is against the exact sealed inputs.

`recovery(project_id, model_id)` additionally replays every ticket review/update chain and rebuilds the current state projection. It returns the revision, ticket-projection, and state-projection digests with `ledgerRowsChanged: 0` and `repairRequired: false` when healthy.

## Closed schemas

Published contracts are:

- `continuity-engine-append-request.schema.json`
- `continuity-engine-revision.schema.json`
- `continuity-defect-ticket.schema.json`
- `continuity-ticket-review-request.schema.json`
- `continuity-ticket-review.schema.json`
- `continuity-dependent-state-update.schema.json`
- `continuity-state-projection.schema.json`
- `continuity-engine-replay.schema.json`
- `continuity-engine-recovery.schema.json`
- `continuity-engine-common.schema.json` for closed shared definitions

Runtime validation is authoritative and also rejects unknown fields at every nested boundary.

## Integration hooks

`ContinuityEngineService` is transport-neutral and exposes:

- `append(request)`
- `get(project_id, model_id, revision_id=None)`
- `review_ticket(request)`
- `ticket_projection(ticket_id)`
- `state_projection(project_id, model_id, revision_id=None)`
- `replay(project_id, model_id)`
- `recovery(project_id, model_id)`

`ContinuityEngineStore` also exposes builders for an exact binding bundle, source span, temporal point, and upstream item reference. These are the intended hooks for a later UI/API/CLI registration owner. Suggested presentation surfaces are a severity/domain ticket queue, a side-by-side cited-span comparison, an intentional-change/fix resolution form, and a source-versus-overlay state inspector.

Card or Avatar workflows should first append their outputs through their owning, evidence-preserving subsystems. The continuity compiler may then cite those immutable semantic candidates or upstream records with truthful agent/provider provenance. This module does not impersonate an Avatar and does not record Card experience itself.

## Acceptance mapping

1. **Every defect cites conflicting spans.** Ticket validation requires at least two full source-span records and at least one distinct earlier/later pair, and deterministic replay recomputes the same ticket.
2. **Intentional contradiction can be resolved.** Intentional changes have their own finding class and a human-only `accept-intentional-change` review path with an exact resolution.
3. **Accepted fixes update dependent state.** An accepted fix or intentional change appends a dependent-state update and immediately changes the continuity state projection, without mutating any upstream or source record.
