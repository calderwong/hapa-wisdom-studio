# Schema catalog

The `schemas/` directory is the canonical JSON contract collection. Schemas
describe payload shape, closed fields, stable IDs, enums, and authority blocks;
they do not prove that an assertion is true, a model is ready, a proposal is
good, or a person approved it.

## Find a contract

| Family | Representative schemas | Meaning |
| --- | --- | --- |
| Service and release | `public-doc.schema.json`, `smoke-receipt.schema.json`, `release-documentation.schema.json` | Public reader and release evidence envelopes. |
| Backup and portability | `workspace-backup-manifest.schema.json`, `project-bundle-manifest.schema.json`, `memory-portable-manifest.schema.json` | Whole-workspace recovery, scoped project transfer, and body-free memory inventory are different products. |
| Sources and evidence | `source-registry.schema.json`, `evidence-capsule.schema.json`, `evidence-anchor.schema.json` | Immutable source identity and exact evidence custody. |
| Cards and learning | `wisdom-card.schema.json`, `card-protocol-run.schema.json`, `card-experience-event.schema.json` | Card definitions, bounded runs, and observed Experience. |
| Story state | `character-profile-revision-request.schema.json`, `temporal-model-revision.schema.json`, `knowledge-model-revision.schema.json`, `world-systems-revision.schema.json` | Append-only story-state proposals and projections. |
| Revision and review | `revision-branch-diff.schema.json`, `patch-preview.schema.json`, `partial-merge-acceptance-aggregate.schema.json`, `rewrite-variant.schema.json` | Proposed changes and explicit decision lineage. |
| Agents and providers | `resolved-actor.schema.json`, `local-provider-capability-qualification.schema.json`, `ai-job.schema.json` | Identity discovery, exact capability evidence, and durable work state. |
| Memory | `memory-doctor.schema.json`, `memory-operations-audit.schema.json`, `memory-compaction-node.schema.json` | Integrity, replay, compaction, and rollback verification. |

`hapa-node.json` maps interface and manifest keys to the applicable schemas. The
machine release contract in `docs/release-surface-contract.json` pins the small
cross-section required for release/recovery documentation and verifies every
listed file parses as JSON.

## Versioning and compatibility

- Treat `schemaVersion` as data, not decoration. Readers must reject unsupported
  major contracts instead of guessing.
- Add fields only according to the schema’s closed/open object rule. Most command
  inputs are intentionally closed to prevent typo-driven authority changes.
- Preserve stable identifiers and prior revisions. A new schema or projection
  does not rewrite an earlier event.
- Migration evidence must name source and destination versions, row counts,
  digest/replay results, and rollback or invalidation behavior.
- UI labels may simplify technical enums, but receipts retain exact stored values.

## Validation and provenance

Validate at the boundary and again before persistence when an operation joins
records. A valid shape is only the first gate. Exact source version, actor,
provider/model, timestamps, digests, lineage parents, access realm, and authority
must remain visible in the stored record or its joined projection.

For a safe fixture, validate repository-owned synthetic JSON in a disposable
database and assert zero unexpected writes. Do not paste a private manuscript or
credential into an online schema validator. The release verifier itself performs
local parsing only and emits document/schema digests without document bodies.

