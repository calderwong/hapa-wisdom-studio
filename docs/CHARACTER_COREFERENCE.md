# Character Coreference

Character coreference is the project-scoped, append-only record of whether two or more observed character names refer to the same narrative identity. It is a derived projection, not a rewrite of manuscript text, a Character Story Object, the accepted manuscript head, or canon.

The implementation lives in `hapa_wisdom_studio/character_coreference.py`. Its four closed contracts live in:

- `schemas/character-coreference-command.schema.json`
- `schemas/character-coreference-resolution.schema.json`
- `schemas/character-coreference-projection.schema.json`
- `schemas/character-coreference-replay.schema.json`

## Truth and authority boundary

An alias preserves the exact surface form observed in source text and may optionally bind to an existing Character Story Object. An alias ID cannot later change its surface form or Character binding. Merging aliases changes only the rebuildable coreference projection; it does not delete either alias or declare a canonical story fact.

The sealed authority block on every resolution, projection, and replay asserts:

- source text is preserved;
- aliases are never deleted;
- Story Objects and the manuscript head are not mutated;
- no canon or external mutation is performed; and
- a decision can be reversed only by appending another decision.

Human confirmation is required for `merge`, `keep-separate`, and `reverse`. Provider-model and deterministic actors may only append an uncertain `defer` candidate. A provider candidate cannot silently become a merge.

## Operations

| Operation | Meaning | Required authority | Projection effect |
| --- | --- | --- | --- |
| `defer` | The aliases may collide, but evidence is ambiguous. | Human, provider-model, or deterministic extractor; confidence below `0.8` | Aliases remain separate and the collision remains visible. |
| `keep-separate` | The aliases are confirmed to denote distinct characters. | Human, with distinct-character source evidence | Aliases remain separate under an active constraint. |
| `merge` | The aliases are confirmed references to one character identity. | Human, confidence at least `0.8`, with same-character source evidence | A non-canon cluster is projected. |
| `reverse` | A prior active merge was wrong. | Human, with reversal evidence | The target merge is excluded when the projection is rebuilt. |

An active `defer` or `keep-separate` record blocks a merge. A human `keep-separate` decision must explicitly supersede every active deferral in its scope; after that, a lower-authority deferred candidate cannot reopen the confirmed separation. A later human merge may proceed only when it explicitly lists every active collision in its scope in `supersedesResolutionIds`. Each superseding resolution must contain the complete alias scope of every collision it supersedes. This makes transitions reviewable and prevents a partial decision from accidentally dismissing unresolved aliases.

A reversal names one earlier active merge and repeats that merge's exact alias scope. It never updates or deletes the original merge. The store rebuilds the merge graph without the reversed edge and rejects a reversal that would not actually separate its target aliases.

## Evidence contract

Every alias in every resolution requires at least one evidence span. Evidence records are closed, digest-sealed records that bind all of the following:

1. project and source-document ID plus source-document digest;
2. manuscript-version ID plus immutable content digest;
3. chunk ID, chunk digest, and chunk containment;
4. exact quote start/end offsets and quote digest;
5. exact alias-mention subspan, text, and digest; and
6. the alias ID, evidence role, and `source-text` truth status.

Offsets are Python/Unicode code-point offsets over the stored manuscript content. On append, history, projection, and replay, the quote and mention are sliced again from the manuscript and compared with their sealed text and digests. The chunk is also replayed against its version. A stale offset, changed quote, cross-project reference, unknown Character binding, or digest mismatch fails closed.

Central events contain only IDs, operation metadata, evidence-record digests, and projection digests. Source quotes and mention bodies stay out of event payloads. Commands containing a private `/Users/...` or `file://...` custody path are rejected.

## Provenance

Every resolution carries one of three closed provenance forms:

- `human`: an actor ID beginning with `human:`, `human-decision` truth status, and no provider/model/invocation claim;
- `provider-model`: complete execution, run, provider, model, and invocation IDs with `provider-hypothesis` truth status; or
- `deterministic-extractor`: a `system:` actor, execution ID, no provider/model/invocation claim, and `deterministic-candidate` truth status.

The caller-facing server or CLI must construct provenance from trusted authentication and executor context. It should not copy caller-supplied actor or provider identities without verification.

## Append and concurrency model

`CharacterCoreferenceStore.append(project_id, command)` performs one transaction:

1. validate the closed command and compute its digest;
2. replay immutable history and source evidence;
3. compare the command's expected parent ID and digest with the current head;
4. enforce actor, collision, merge, supersession, and reversal rules;
5. construct and validate a digest-sealed resolution;
6. rebuild and validate the candidate projection;
7. insert the immutable resolution, advance the rebuildable stream head, and append a body-free event.

Resolution IDs are idempotency keys. Repeating the identical command returns the existing resolution. Reusing an ID for a different command fails. Parent ID and parent digest provide optimistic concurrency; stale commands fail without a resolution or event write.

SQLite triggers reject updates and deletes on resolution rows. The stream row is deliberately a mutable projection pointer, so it can be checked against history. `replay(project_id)` reports linear-chain, source-evidence, and stream-head health without repairing state.

## Projection

`projection(project_id)` deterministically rebuilds:

- all immutable alias records;
- active merged clusters and the resolution that selected each display alias;
- aliases that remain singletons;
- active confirmed-separation constraints;
- active unresolved collisions; and
- prior merges plus the reversal records that disabled them.

Cluster status is `resolved-merge-not-canon`. A canonical alias is a display selection inside this projection; it does not rename a Story Object or make a canon declaration. The projection and every head pointer carry digests so drift can be detected.

## Persistence

The isolated store initializes two tables without changing the central database module:

- `character_coreference_resolutions`: immutable linear records, one numbered stream per project;
- `character_coreference_streams`: rebuildable project head pointer.

All resolutions retain their full evidence and provenance. Reversals and supersessions retain the earlier records and make their status derivable from history.

## Integration hooks still required

The domain module is intentionally isolated. Product integration should add these hooks in the owning surfaces:

1. Instantiate one `CharacterCoreferenceStore` beside the other project stores.
2. Add authenticated API endpoints for append, one resolution, history, projection, and replay. Build provenance from trusted server context and map `CharacterCoreferenceError.status` and `.document()` to responses.
3. Add CLI parity for the same operations, including expected parent ID/digest and machine-readable output.
4. Register the four schemas in node/capability metadata and include both tables in database backup, recovery, and diagnostic allowlists.
5. In semantic distillation, append provider or deterministic `defer` records for alias candidates. Never auto-merge a candidate. Route confirmed merge/separation/reversal through explicit human review.
6. In the Character UI, show unresolved collisions, exact source excerpts, model/extractor provenance, active constraints, immutable history, supersession, and a reversal action. Label clusters as derived and non-canon.
7. Add surface tests proving API/CLI/UI parity, authentication-derived actor attribution, exact response contracts, and restart persistence.

Until those hooks are added, the module is directly usable by Python callers and fully persists to its own tables, but it is not yet exposed by the standard UI/API/CLI or guaranteed to be included in central backup tooling.

## Focused verification

`tests/test_character_coreference.py` covers source-bound merges, reversible history, uncertain provider and deterministic candidates, explicit human supersession, confirmed separation, actor authority, optimistic concurrency, idempotency, append-only triggers, head-drift replay, closed schemas, and preservation of manuscript and Story Object state.
