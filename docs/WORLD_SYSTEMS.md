# World Systems Model

The World Systems model is an append-only analysis layer for places, factions, institutions, rules, resources, constraints, pressures, stocks, flows, delays, feedback loops, and attributed mental models. It is designed for long-form narrative continuity: a consumer can inspect one immutable revision, compare revisions, filter a structural view, or replay the entire model chain without changing manuscript truth.

The implementation is intentionally isolated in `hapa_wisdom_studio/world_systems.py`. It does not register routes, commands, manifest capabilities, or UI panels. Those are explicit integration steps rather than hidden side effects.

## Acceptance contract

The canonical `wis-041-world-systems` acceptance gates map directly to runtime contracts:

1. **World claims cite prose/research.** Every world object, claim, edge, stock, flow, delay, loop, and mental model has one or more immutable `evidenceBindingIds`. A truth-status/evidence-status matrix rejects claims that lack the evidence type they declare. Prose bindings pin a manuscript digest, hierarchy projection, unit ID, and unit digest. Research bindings pin the frozen Source Registry, report digest, exact section locator, locator digest, and citation URI. Semantic bindings pin the candidate revision, payload digest, source unit, review projection, and complete provider/model/adapter/prompt provenance. Semantic material is always labeled `semantic-candidate-not-canon`.
2. **System edges carry polarity/assumptions.** Every `systemEdge` requires an explicit polarity and at least one assumption. Flows also carry polarity and assumptions. Every assumption is its own evidence-bound, provenance-sealed record rather than prose embedded in an edge.
3. **Decorative versus structural relevance is visible.** Every material world/system record carries a sealed relevance object with `structural`, `decorative`, or `uncertain`, a systems role, rationale, and evidence. The immutable revision index reports relevance counts and IDs by collection. The projection query filters by relevance and object kind without changing the model.

## Domain model

| Record | Purpose | Required systems semantics |
|---|---|---|
| `worldObject` | Stable identity for a place, faction, institution, rule, resource, constraint, or pressure | Truth/evidence state, relevance, provenance |
| `worldClaim` | Bounded proposition about one object | Predicate, optional exact temporal point, evidence and uncertainty |
| `assumption` | Inspectable premise behind system reasoning | Status, confidence, evidence, provenance |
| `systemEdge` | Directional world relationship | From/to objects, relationship type, polarity, non-empty assumptions |
| `stock` | State of a resource held somewhere or by someone | Exact/bounded/qualitative/unknown level and exact temporal point |
| `flow` | Transfer or change to a resource stock | Source/target, rate, polarity, assumptions, optional delay |
| `delay` | Lag between a cause and effect | Typed cause/effect references, duration, start/end temporal points |
| `feedbackLoop` | Reinforcing, balancing, mixed, or unknown loop | Ordered member sets, net polarity, assumptions, optional delays |
| `mentalModel` | Explicitly attributed way a holder represents the system | Holder, represented objects/claims, status, temporal point; never inferred canon |

Measures use one of four explicit modes: `exact`, `bounded`, `qualitative`, or `unknown`. The validator prevents an “unknown” measure from smuggling in a numeric value and prevents an exact measure from declaring unequal bounds.

Constraints and pressures are world objects so they can participate in claims, edges, delays, loops, evidence, and relevance projections. This is more useful than keeping them as unaddressable text labels.

## Evidence and time

A world revision binds one exact, immutable Temporal Model revision. Stocks, flows, mental models, and both ends of delays require temporal points. Claims and edges may be atemporal or bind an exact point. A temporal point seals:

- temporal revision and record digests;
- story event and event digest;
- story ordinal, when known;
- optional discourse occurrence, digest, and ordinal;
- hierarchy units and temporal-source bindings.

Append re-derives every point from the pinned Temporal Model and re-derives every prose, semantic, and research binding from its origin store. Fabricated or stale bindings fail before any model, revision, ticket, or event row is written.

The store records source identities, digests, locators, and provenance. It does not copy raw manuscript prose or research text into the world model.

## Authority boundary

Every revision has the fixed authority layer `world-systems-analysis-candidate` and `canonStatus: not-canon`. The runtime refuses requests that claim any of the following:

- canon or accepted-head mutation;
- Temporal Model, semantic candidate, or Source Registry mutation;
- Avatar participation that did not occur;
- ticket review as story truth;
- automatic promotion.

Provider and agent output can participate, but its exact provenance and candidate status remain visible. A human-authored hypothesis requires human provenance. Review decisions append to conflict tickets only; they cannot rewrite the world revision that produced the conflict.

## Append and replay lifecycle

World revisions are complete immutable snapshots connected by an exact parent revision ID and parent record digest. The root is `1.0.0` with `changeClass: initial`. Later revisions must follow strict patch/minor/major SemVer progression from the current tail. Request and idempotency identities are unique within a model.

SQLite triggers prevent update and delete operations on:

- world model identities;
- world revisions;
- conflict tickets;
- conflict-ticket reviews.

“Current” is a read projection of the maximum immutable sequence; there is no mutable head pointer. Replay validates sequence continuity, parent digests, SemVer progression, record digests, derived indexes, deterministic conflicts, and ticket indexes. Replay performs zero writes and does not silently revalidate against newer external evidence.

## Deterministic review tickets

The compiler creates stable, digest-sealed tickets for:

- contradictory claims on the same subject/predicate/time axis;
- mixed supporting and contradicting evidence;
- conflicting polarity on the same directional edge axis;
- incompatible stock levels at the same holder/resource/time point;
- effects ordered before their declared causes;
- feedback type versus net-polarity mismatch;
- structural/decorative classification disagreement for the same claim axis.

Ticket IDs derive from the model revision, conflict type, and sorted facts. Human review supports acknowledge, resolve, dismiss, and reopen as its own optimistic, append-only chain. A “resolved” ticket means the review item was handled; it is not a retroactive assertion of canon.

## Schemas

Closed JSON Schemas are published for every exchange boundary:

- `schemas/world-systems-append-request.schema.json`
- `schemas/world-systems-revision.schema.json`
- `schemas/world-system-conflict-ticket.schema.json`
- `schemas/world-system-ticket-review-request.schema.json`
- `schemas/world-system-ticket-review.schema.json`
- `schemas/world-systems-projection.schema.json`
- `schemas/world-systems-replay.schema.json`

Runtime validation is also closed and digest-aware; JSON Schema is not treated as the only trust boundary.

## Integration hooks

The isolated implementation exposes `WorldSystemsStore`, `WorldSystemsService`, builders, sealers, and validators. A later integration change should wire these without changing their authority semantics:

- API: append/get/history/projection/replay and ticket-review routes;
- CLI: exact parity for append, show, history, structural/decorative views, replay, and review;
- registry/manifest: capability and schema declarations;
- database diagnostics: counts for the four new immutable tables;
- UI: Story World graph, structural/decorative switch, stocks-and-flows view, feedback-loop view, timeline bindings, mental-model inspector, and conflict inbox;
- semantic bridge: convert reviewed `world-system` candidates into explicitly non-canon append requests with exact provider provenance;
- continuity consumers: read a pinned world revision and its open ticket projection instead of inferring mutable world truth.

No integration should mutate an existing revision to “accept” a claim. A user-approved change creates a new world revision (and, if requested through the proper manuscript authority path, a separate manuscript revision).

## Focused verification

`tests/test_world_systems.py` covers exact prose/semantic/research/temporal evidence, all domain records, polarity and assumptions, structural/decorative projection, temporal systems state, deterministic conflicts, human-only review, fail-closed stale evidence, SemVer/idempotency/replay, immutable tables, closed runtime contracts, and the seven published schemas.
