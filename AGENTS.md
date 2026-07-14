# Hapa Wisdom Studio Agent Guide

## Role

`hapa-wisdom-studio` is the local-first Writer's Studio and authoring origin for
the 160-card Hapa Wisdom catalog. Its built-in engine turns bounded Context +
Writing inputs into deterministic, source-labeled Card evidence scaffolds,
revision handoffs, and append-only experience. Semantic conclusions and prose
changes require explicit human action or a future verified provider.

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
