# Memory Inspector and Story World identity/knowledge view

Implemented for MWP-041 on 2026-09-20.

## What is authoritative

The inspector is a projection over existing append-only stores. It does not introduce a second memory truth model.

- **Actual** counts immutable recorded occurrences. “Actual” means recorded with custody, not omniscient truth.
- **Red, Blue, and Green** display their independently sealed memory artifacts, model provenance, claims, omissions, and unresolved issues.
- **Perspective** displays structured perspective states with distinct agent identity, character incarnation, compiler execution, realm, timeline, canon snapshot, and knowledge cutoff.
- **Compaction** displays current/stale projection state, invalidations, replacement node IDs, and explicit re-compaction diffs.
- **Story World identity and knowledge** displays append-only knowledge/belief model revisions, temporal bindings, accepted-head observations, identity bindings, claims, and point-in-time access states on story-order and discourse-order axes.

An empty section is reported as empty. The inspector does not infer a timeline, canon snapshot, incarnation, or character observation boundary from prose when the corresponding authoritative record is absent.

## Editing boundary

Inspector edits append `hapa.memory-inspector-annotation.v1` records of kind `annotation`, `proposal`, or `decision`. Every entry records an exact target, actor, rationale, client request ID, optional parent entry, digest, and an authority block that denies source, accepted-state, canon, manuscript, and external-publication mutation.

The table is protected by no-update and no-delete triggers. Reusing the same actor/client-request pair is idempotent only when the complete deterministic entry identity matches; otherwise it fails closed.

## Surfaces

- Studio: Story World → Memory Inspector
- API: `GET /v1/memory/inspector-overview?projectId={projectId}`
- API: `GET|POST /v1/memory/inspector-annotations`
- CLI: `memory inspector`, `memory inspector-entries`, `memory inspector-entry`, and `memory inspector-entry-show`
- Schemas: `schemas/memory-inspector-overview.schema.json` and `schemas/memory-inspector-annotation.schema.json`

All API routes retain the Studio authentication gate. Browser mutations retain the exact-Origin and session-bound CSRF gate. Loading or refreshing the inspector invokes no model.

## Verification

Focused verification covers authenticated reads, CSRF behavior inherited by the route family, append-only idempotency, source-count preservation, trigger enforcement, CLI parity, closed schema/manifest registration, JavaScript syntax, responsive layout, reduced-motion behavior, and the existing memory and knowledge-belief regression suites.
