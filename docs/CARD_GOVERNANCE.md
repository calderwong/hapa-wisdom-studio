# Card Lifecycle Governance

`CardGovernanceService` is the Hapa Wisdom Studio origin-writer boundary for
append-only Card lifecycle decisions. It governs immutable rows already present
in `card_revisions`; it does not rewrite imported CSV source, prior Card payloads,
or Experience.

## Authority and ownership

- Hapa Wisdom Studio owns Wisdom Card definitions, Card revisions, lifecycle
  events, and Card-governance cases.
- A human approval is required for every lifecycle event. The approver identity
  must be `human` or begin with `human:` and the closed decision is `approved`.
- Hapa Anvil may evaluate exported immutable envelopes but does not acquire
  authoring, approval, activation, retirement, or supersession authority.
- Overwind, Lore, and other subscribers receive no write during this local
  implementation task.

Configured Card revisions created before this governance plane remain available
through a truth-labeled `legacy-source-default` projection. That compatibility
projection is active but explicitly records
`approvalStatus: legacy-pre-governance-source-default`. The first governed action
must register the exact current revision with explicit human approval.

## Lifecycle

| Action | Allowed state | Result | Definition change |
| --- | --- | --- | --- |
| `register` | ungoverned source revision | `draft` or `active` | No |
| `definition-change` | `active` or `deprecated` | staged `draft`; existing current revision keeps routing | Yes |
| `activate` | staged `draft` | `active`; Card current pointer moves to the staged revision | No additional change |
| `deprecate` | `active` | `deprecated` and still routable | No |
| `reactivate` | `deprecated` | `active` | No |
| `retire` | `active` or `deprecated` | terminal `retired`, excluded from default routing | No |
| `supersede` | `active` or `deprecated` | terminal `retired` with exact replacement Card/revision | No |

Retirement and supersession are terminal. Historical events, cases, and Card
revisions remain queryable. A replacement is a different Card whose exact
revision must itself be current and `active` or `deprecated`.

Only strict `MAJOR.MINOR.PATCH` versions are accepted. A staged definition
change declares `major`, `minor`, or `patch`, and the next version must be the
exact corresponding bump. Activation and status-only actions use
`changeClass: none` and may not alter the staged/current version.

## Evidence and exact revision lineage

Every action after registration cites at least one immutable record. In
particular, a `definition-change` event seals:

- the exact prior `card_revisions.id`;
- the exact new child `card_revisions.id` whose `parent_revision_id` is that
  prior revision;
- one or more evidence references;
- the explicit human approval and its digest;
- the semantic version and change class;
- optimistic parent event ID/digest, idempotency key, request digest, and event
  digest.

An evidence reference may name:

1. a sealed `hapa.card-experience-ledger.v2` event whose Card ID, Card revision
   ID, and event digest all match the exact prior revision; or
2. an immutable `hapa.card-governance-case.v1` record bound to that prior
   revision.

Governance cases may aggregate sealed Experience or cite an external immutable
artifact by ID and digest. External-artifact existence is not asserted by this
SQLite store; the case truth status and human lifecycle approval remain visible.
The case row itself becomes append-only and digest sealed once recorded.

The separate Wisdom candidate ledger may bind these cases as explicitly
`supporting` or `counterexample` evidence. A mined candidate remains a proposal,
even after a human marks it `approved-for-separate-authoring`: approval permits
authoring a separate Card revision for this governance plane and never mutates
the Card, routing projection, or canon. See
`WISDOM_CANDIDATE_MINING_2026-09-20.md`.

## Current routing policy

`CardGovernanceService.routing()` is the canonical core routing projection:

- ungoverned legacy-source Cards, `active`, and `deprecated` Cards are returned
  by default;
- staged/draft, retired, and superseded Cards are excluded;
- an ordered explicit Card-ID request may retrieve any status and labels a
  noncurrent result `explicit-noncurrent`;
- every result is revision- and semantic-version-specific and digest sealed.

The existing verified-provider `SemanticCardRouter` remains on its separately
sealed v1 contract, which hard-requires complete 160-Card accounting and a
current provider canary. This task deliberately does not silently change that
provider contract or its canary. A future versioned adapter must consume the
governance routing projection, retain excluded-Card accounting, and reverify the
provider before lifecycle filtering is enabled on that surface. Direct callers
must use `CardGovernanceService.routing()` for lifecycle-aware selection today.

## Persistence and replay

The service lazily creates two local tables:

- `card_governance_cases`: immutable case records;
- `card_governance_events`: an immutable, linearly hash-linked lifecycle chain
  per Card.

SQLite triggers reject update and delete on both tables. Current status, pending
draft, semantic version, supersession, and routing eligibility are rebuilt from
the event chain. `replay()` performs no writes and reports zero ledger rows
changed. The `cards.current_revision_id` field remains a rebuildable projection:
a staged definition change restores/retains the prior active revision and an
activation moves it to the exact staged revision. No `card_revisions` row or
payload is updated or deleted.

## Contracts

- `schemas/card-governance-command.schema.json`
- `schemas/card-governance-event.schema.json`
- `schemas/card-governance-case.schema.json`
- `schemas/card-governance-projection.schema.json`
- `schemas/card-governance-routing.schema.json`

All object shapes are closed. Runtime validation additionally checks database
ownership, direct revision parentage, semantic-version bump rules, evidence
digests, explicit human identity, lifecycle legality, optimistic tail identity,
idempotency, and stored chain integrity.

## Deliberate limitations

- This core lane adds no HTTP, CLI, or browser adapter.
- It governs revisions but does not forge or edit Card definition payloads; a
  candidate revision must already have been appended by an authorized origin
  writer/importer workflow.
- It does not automatically register the existing 160 Cards, because inventing
  retroactive human approvals would be false. They remain explicitly labeled
  legacy-source defaults until individually or batchwise human-approved through
  a future adapter.
- It does not infer whether a change is major, minor, or patch; the human-approved
  command declares the class and the service enforces the corresponding version.
- It does not certify evidence quality, Card utility, literary quality, canon,
  or Avatar participation.
