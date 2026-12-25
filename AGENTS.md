# Hapa Wisdom Studio Agent Guide

<!-- HAPA_ECOSYSTEM_AGENT_CONTEXT_START -->
## Ecosystem stage and claim discipline

- Treat this repository's Hapa-facing work as **First Pass / Prototype Stage** unless the owning docs explicitly declare a narrower, evidence-backed maturity for the capability in scope. Never imply a general stability, compatibility, availability, support, or production-readiness guarantee.
- `Core` means important to current ecosystem operation, not production-ready. Preserve explicit local states such as released, verified, MVP, scaffold, deprecated, or archive/reference, and keep each claim bounded to its evidence.
- Use Hapa as an artist kit: apps/nodes are work surfaces or specialized paints, Cards/Decks are reusable swatches and recipes, agents are paintbrushes, and protocols keep the canvas attributable and reversible. Begin from the nearest existing app, Card, agent pattern, or protocol as a jump-off point; inspect it, adapt it, verify it, and write useful evidence back.
- Preserve origin ownership, custody, authority, privacy, licenses, upstream attribution, and lineage. Hapa presence or integration never transfers upstream ownership.
- The open invite to for-profit and nonprofit teams is exploratory. Do not imply partnership, endorsement, acceptance, compatibility, decentralization, funding, nonprofit status, commerce capability, or commercial terms without separate evidence and explicit human approval.
- Canonical guidance: `$HAPA_FRONT_DOOR_ROOT/docs/ECOSYSTEM_STAGE_AND_PARTICIPATION.md` ([public copy](https://github.com/calderwong/hapa/blob/main/docs/ECOSYSTEM_STAGE_AND_PARTICIPATION.md)).
<!-- HAPA_ECOSYSTEM_AGENT_CONTEXT_END -->

## Capability orientation for agents

- **Paint/work surface:** Card-guided manuscript and story-state analysis,
  storyboarding, evidence review, and reversible revision proposals.
- **Paintbrushes:** humans are always valid bounded actors; providers, Registry
  identities, Hermes profiles, and Avatar Councils count only when their
  separate readiness, invocation, identity, and receipt requirements pass.
- **Jump-off material:** the source-labeled 160-card Wisdom catalog and accepted
  project records. Preserve exact sources and truth labels when adapting them.
- **Current claim:** `working-mvp` for the documented local surfaces. The
  Overwind publication adapter remains planned; never label a local Card record
  acknowledged or replicated.
- **Ownership:** this repo owns Writer's Studio records; providers retain their
  services/models, Registry retains identity, Overwind retains acknowledged
  subscriber history, and Hapa Lore/canon promotion requires explicit approval.

## Role

`hapa-wisdom-studio` is the local-first Writer's Studio and authoring origin for
the 160-card Hapa Wisdom catalog. Its built-in engine turns bounded Context +
Writing inputs into deterministic, source-labeled Card evidence scaffolds,
revision handoffs, and append-only experience. Semantic/provider candidates
require an explicitly verified provider where the contract calls for one;
accepted-head and canon changes remain separate explicit human decisions.

## Source of truth

- `hapa_wisdom_studio/` owns the SQLite schema, card importer, routing,
  distillation, API, CLI, and event/writeback behavior.
- `web/` is the operator UI. It must use the same `/v1/*` contracts as agents.
- `schemas/` defines portable card, context-packet, and revision-transaction
  envelopes.
- `docs/ARCHITECTURE.md` and `docs/CARD_AND_NARRATIVE_SCHEMA.md` define the
  system boundaries and durable data model.
- The original research corpus remains at
  `$HAPA_DESKTOP_ROOT/boba-tea-strum-set`; this repo stores its provenance and
  imports the CSV without rewriting it.

## Safe edit boundaries

- Keep the service loopback-first and every `/v1/*` route authenticated.
- Never overwrite card history, manuscript versions, story-object revisions,
  card experience, or the event ledger. Append a new record and move the
  current projection pointer.
- A recommendation is not an accepted manuscript change. Proposals remain
  reversible until an explicit apply/accept decision.
- Keep source text, author intent, reader observation, agent inference, canon,
  and hypothesis truth-labeled.
- Do not present deterministic extraction as semantic distillation,
  model-authored literary judgment, or Avatar reasoning.
- Treat every local council/roster entry as a role template. A run may claim
  Avatar participation only when it records a verified runtime actor and
  provider invocation; a registry identity or configured endpoint alone is not
  participation.
- Read server-owned `hapa.ai-readiness.v1` before exposing a run mode. Keep only
  deterministic `evaluate` available until the required provider capabilities
  pass bounded structured-inference verification, and reject unavailable modes
  before any run, transaction, proposal, or Experience write.
- Databases, tokens, imported manuscripts, and runtime artifacts remain outside
  Git by default under `~/.hapa-wisdom-studio/`.

## Hapa connectivity

- Origin writer: this app owns Wisdom Card authoring, story state, cases, and
  revision transactions.
- Standards: Hapa Anvil can evaluate/forge exported Card envelopes.
- Subscriber truth: acknowledged universal Card events belong in Overwind
  Postgres; Elasticsearch and Redis remain rebuildable serving projections.
- Agent identities: Hapa Agent Registry may supply Avatar identities; local
  role slots are non-participating templates, not executed agents.
- Lore: accepted lessons may be promoted to Hapa Lore with explicit approval.
- Coordination: the canonical append-only board is
  `hapa-app-hapa-wisdom-studio` in Hapa Overwatch Kanban / Quest Keeper.

## Verification

```bash
python3 -m unittest discover -s tests -v
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-smoke.sqlite3 smoke
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-smoke.sqlite3 status
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-smoke.sqlite3 readiness
python3 -m hapa_wisdom_studio --db /tmp/hapa-wisdom-smoke.sqlite3 capabilities
```


## New Application Build Gate

Whenever an agent picks up, resumes, or receives a handoff for a new application build task, it MUST complete this gate before implementation:

1. Re-read `$HAPA_FRONT_DOOR_ROOT/docs/HAPA_PROTOCOL_STANDARDS.md` on every pickup, resume, or handoff; a prior task review does not carry forward.
2. Confirm the intended app root and repository boundary. Every new standalone app MUST be initialized as its own Git repository before implementation files are created. If the app intentionally belongs in a monorepo, verify that the app path is tracked by that repository before implementation; do not create an accidental nested repository.
3. Inspect `git status --short --branch`, then establish or update the app README and `AGENTS.md` so Hapa standards remain visible inside the repository.
4. Record the standards review and verified repository root in the task, handoff, session note, or append-only board evidence.


## Completion Commit Protocol

- Finish every implementation pass with the relevant verification gates.
- Review the diff and keep credentials, runtime state, generated build output, and unrelated operator data out of Git.
- Commit completed work before handoff unless the user explicitly asks for an uncommitted draft.
- Use the repository's configured identity; never change global Git identity as part of a task.

## Story Foundry work

Use `StoryFoundry` / `story_foundry_cli` for authored plot, character, chapter,
question and discussion custody. Read `docs/STORY_FOUNDRY.md` for the package
contract and recovery route. A saved answer must come from the actual human;
machine authors add attributed notes. Read the current human revisions before
importing another package. Source file paths are inert references. Resume is
read-only verification, not permission to launch a worker or promote a draft.

### Completion-triggered delivery

Calder's 2026-10-02 correction: do not use a Codex chat as a cron job for
application completion events. Do not create a heartbeat, recurring chat wakeup,
or replacement polling loop for Kindle delivery. Use an explicit manuscript
completion event, preserving the exact book snapshot and existing send receipts.
At the end of an authorized writing pass, import and verify the final saved book,
record completion, then perform the bounded Kindle handoff once through the
available authorized mail transport. Partial checkpoints and ordinary saves are
not completion. See `docs/KINDLE_DELIVERY.md` for the transport boundary and
recovery. A queued event alone is not evidence that email was sent.


### Writing stewardship and continuity

For new tracked manuscript passes, read `docs/STORY_CONTINUITY.md` and the
project’s current writing-protocol records before writing. Maintain event
coordinates, character-state deltas and typed wiki pages in the same coherent
scene checkpoint as the prose. Distinguish local time, causal order, personal
experience, reader disclosure and editorial revision. Do not infer XP or skills
from silence, copy physical resources to a fork, or treat proposed end states
as already earned. Register new skills, mechanics, places and consequential
names; preserve unknowns, exact evidence and history.

At each authorized book close, pin the actual book and declared series context,
assess all 160 current Wisdom Card revisions at book and series scales, record
macro synthesis and reasoned action dispositions, revise, and reassess changed
evidence. Never substitute a filled template for a performed literary review.
Use the owner validator/replay and current human discussion. Explicit tracked
edition gates apply only to their declared books; do not silently opt in or
retcon an earlier draft. No recurring chat job or background writer is implied.


### Write-time knowledge transactions

Read `docs/WRITE_TIME_KNOWLEDGE.md` before a new tracked writing pass. Retrieve
current owner state, record all relied-on construction changes and coverage at
scene/chapter boundaries, append one coherent package, verify readback, then
retrieve the updated basis before dependent continuation. Explicit prospective
policies enforce exact input pins and transaction coverage; legacy chapters are
not retroactively certified. Pending semantic repairs remain proposals. Never
forge a human review, promote canon, bind a fictional portrayal by display name,
or treat an outbox entry as delivered. Preserve active Writer browser drafts.


For explicit post-commit discovery delivery, read
`docs/WRITING_DISCOVERY_DELIVERY.md`. Preserve exact consumed-packet and source
revision bindings, distinguish source commit from destination acknowledgement,
and inspect pending/failed/stale receipts before dependent continuation. Never
accept temporal repair proposals separately when they declare a review group.
Earlier states remain true at their supported story times; ending an interval
does not delete history. Do not claim general local-clock queries or native
Avatar bindings from this route.

## Code and documentation always sync — 2026-12-25

Push what you commit, at once. Code and documentation always sync to this repository's home on GitHub, public or private, and nobody asks Calder about it. Data that a running copy made follows `.hapa/sync.json`; without a rule it stays. Keys never go. Never force. The rule: [Code, documentation and data](https://github.com/calderwong/hapa/blob/main/docs/CODE_DOCS_AND_DATA.md).
