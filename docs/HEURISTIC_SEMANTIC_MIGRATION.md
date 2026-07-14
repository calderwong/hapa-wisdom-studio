# Heuristic-to-semantic migration

The heuristic-to-semantic migration plane lets an operator explicitly prefer a verified provider-backed semantic revision over one exact legacy heuristic record without rewriting, relabeling, or deleting either record.

It exists for mixed-version Studios created before genuine semantic distillation and provider-backed Card answers were available. It does not silently reinterpret those old records. It records a new, append-only relationship between an exact legacy source revision and an exact semantic successor revision.

## Truth boundary

An active migration changes only the migration read projection. It does not change the accepted manuscript head, Story state, canon, Card revisions, source records, semantic records, or external systems. It does not claim Avatar participation. A human must select every mapping.

The retained labels are deliberately specific:

- Legacy Story Object: `legacy-heuristic-preserved`, with its original `heuristic-inference` truth status and extractor identity retained.
- Legacy tag-match Card answer: `legacy-tag-match-heuristic-preserved`.
- Provider-backed successor: `provider-semantic-successor`.
- Migration relationship: `provider-semantic-supersession-not-canon`.
- Rollback: `rolled-back-legacy-preferred`; provider and legacy history remain available.

The legacy Card-answer table did not record the Card revision used when the answer was first created. The migration snapshot says `legacyCardRevisionBinding: not-recorded-at-creation` rather than manufacturing that provenance. It separately seals the current Card revision as `migrationCardBinding` and requires the semantic answer to bind that same revision.

## Eligible exact records

The mapping template inventories records that can be selected. It never performs fuzzy, tag, regex, title, or text matching.

Legacy Story sources must be current `heuristic-inference` revisions produced by one of the original deterministic extractors, must resolve only to the current accepted manuscript head, and must have intact source-chunk digests. Their allowed successor kinds are closed:

| Legacy Story type | Provider semantic kind |
| --- | --- |
| `character` | `entity` |
| `plot_point` | `causal` |
| `timeline_event` | `chronology` |

Story successors must be immutable provider-backed semantic-distillation candidates for the same current head, with complete provider/model/adapter/prompt/request/invocation provenance and exactly one current human `confirm-candidate` review decision.

Legacy Card-answer sources must be current unsuperseded `heuristic-inference` answers for the current manuscript head, with intact evidence-chunk bindings. Their successor must be the current immutable `provider-inference` semantic Card-answer revision for the same head and exact current Card revision, with complete provider/model/adapter/invocation provenance.

An invalid, unreviewed, stale, or ambiguous row is omitted from eligibility and surfaced only as a body-free diagnostic code. A command cannot bypass these checks.

## Append protocol

1. Read the template and capture `expectedHead` plus the exact record IDs and record digests.
2. Select one or more compatible pairs. Every source and target may occur only once.
3. Submit a closed `hapa.heuristic-semantic-migration-command.v1` command with a new migration, revision, request, and idempotency identity.
4. The store replays and rechecks the head, sources, targets, Card binding, provider provenance, human review, compatibility, and active uniqueness before and again inside the atomic append.
5. Read the mixed projection. Healthy active rows prefer the provider semantic record while keeping the legacy row recoverable. Unmapped legacy and semantic records remain visible.

Example apply command:

```json
{
  "schemaVersion": "hapa.heuristic-semantic-migration-command.v1",
  "action": "apply",
  "migrationId": "migration:harbor-characters-001",
  "revisionId": "migration-revision:harbor-characters-001:1",
  "requestId": "migration-request:harbor-characters-001:1",
  "idempotencyKey": "migration-idempotency:harbor-characters-001:1",
  "expectedHead": {
    "manuscriptVersionId": "version-from-template",
    "manuscriptDigest": "64-character-digest-from-template",
    "headDecisionId": null,
    "headDecisionDigest": null
  },
  "expectedParentRevisionId": null,
  "expectedParentRevisionDigest": null,
  "mappings": [
    {
      "mappingId": "mapping:harbor-protagonist",
      "mappingKind": "story-object",
      "sourceRecordId": "legacy-revision-from-template",
      "sourceRecordDigest": "legacy-record-digest-from-template",
      "targetRecordId": "semantic-revision-from-template",
      "targetRecordDigest": "semantic-record-digest-from-template"
    }
  ],
  "rationale": "Prefer the separately reviewed provider semantic entity while retaining the exact legacy extraction."
}
```

The first successful response is an append. Retrying the byte-equivalent semantic command with the same revision, request, and idempotency identities returns the existing sealed record and performs no write. Reusing any of those identities with different inputs fails closed.

Apply and rollback actor identities must begin with `human:`. Provider/model/agent output may supply the semantic successor evidence, but it cannot choose or roll back the migration relationship.

## Rollback and remigration

Rollback is a second append, never a deletion. It must name the same `migrationId`, the exact current migration revision ID and digest, and the current accepted-head binding. Its `mappings` array must be empty because the immutable mappings are already stored.

```json
{
  "schemaVersion": "hapa.heuristic-semantic-migration-command.v1",
  "action": "rollback",
  "migrationId": "migration:harbor-characters-001",
  "revisionId": "migration-revision:harbor-characters-001:2",
  "requestId": "migration-request:harbor-characters-001:2",
  "idempotencyKey": "migration-idempotency:harbor-characters-001:2",
  "expectedHead": {
    "manuscriptVersionId": "current-version-id",
    "manuscriptDigest": "current-64-character-digest",
    "headDecisionId": null,
    "headDecisionDigest": null
  },
  "expectedParentRevisionId": "migration-revision:harbor-characters-001:1",
  "expectedParentRevisionDigest": "apply-revision-record-digest",
  "mappings": [],
  "rationale": "Restore the legacy projection while retaining both exact histories."
}
```

After rollback, the legacy record is preferred again. A newer semantic revision is not substituted automatically. To use it, append a new explicitly mapped migration after inspecting a fresh template.

## Stale and ambiguous state

The mixed projection validates active mappings against live source, target, Card, review, provider, and accepted-head state. If a later semantic revision becomes current, a Card revision changes, a legacy record is superseded, or the manuscript head changes, the row becomes `stale-active-mapping-fail-closed`. Its preferred record becomes `none-pending-explicit-remigration-or-rollback` so the Studio never quietly chooses between incompatible histories.

The recovery audit fails when any sealed migration chain fails replay, an active source or target is multiply claimed, or an active mapping is stale. Recovery is read-only.

## API

The standard surfaces are:

| Method | Route | Purpose |
| --- | --- | --- |
| `GET` | `/v1/projects/{projectId}/heuristic-semantic-migration-template` | Eligible exact rows and fail-closed diagnostics |
| `GET` | `/v1/projects/{projectId}/heuristic-semantic-projection` | Mixed legacy/provider projection |
| `GET` | `/v1/projects/{projectId}/heuristic-semantic-migrations` | Migration histories |
| `GET` | `/v1/projects/{projectId}/heuristic-semantic-migrations/recover` | Project recovery audit |
| `GET` | `/v1/projects/{projectId}/heuristic-semantic-migrations/{migrationId}` | One migration, mappings, and revisions |
| `GET` | `/v1/projects/{projectId}/heuristic-semantic-migrations/{migrationId}/replay` | Sealed chain replay |
| `POST` | `/v1/projects/{projectId}/heuristic-semantic-migrations` | Append an apply command |
| `POST` | `/v1/projects/{projectId}/heuristic-semantic-migrations/{migrationId}/rollback` | Append a rollback command |

API writes are attributed to the authenticated human operator by the server; a typed body field cannot impersonate another actor. The closed command body remains the same across API and CLI.

## CLI

```bash
python -m hapa_wisdom_studio.cli semantic-migration template PROJECT_ID
python -m hapa_wisdom_studio.cli semantic-migration projection PROJECT_ID
python -m hapa_wisdom_studio.cli semantic-migration list PROJECT_ID
python -m hapa_wisdom_studio.cli semantic-migration show PROJECT_ID MIGRATION_ID
python -m hapa_wisdom_studio.cli semantic-migration apply PROJECT_ID apply-command.json
python -m hapa_wisdom_studio.cli semantic-migration rollback PROJECT_ID MIGRATION_ID rollback-command.json
python -m hapa_wisdom_studio.cli semantic-migration replay PROJECT_ID MIGRATION_ID
python -m hapa_wisdom_studio.cli semantic-migration recover PROJECT_ID
```

The request argument may be a JSON file path or one JSON object string. The Studio UI builds the same closed command from template rows; it does not have a privileged migration path.

## Contract files

- `schemas/heuristic-semantic-migration-common.schema.json`
- `schemas/heuristic-semantic-migration-command.schema.json`
- `schemas/heuristic-semantic-migration-revision.schema.json`
- `schemas/heuristic-semantic-migration-put-result.schema.json`
- `schemas/heuristic-semantic-migration-template.schema.json`
- `schemas/heuristic-semantic-migration-projection.schema.json`
- `schemas/heuristic-semantic-migration.schema.json`
- `schemas/heuristic-semantic-migration-list.schema.json`
- `schemas/heuristic-semantic-migration-replay.schema.json`
- `schemas/heuristic-semantic-migration-recovery.schema.json`

All migration envelopes are closed. Embedded legacy payloads, semantic payloads, and provider-provenance documents remain opaque snapshots governed by their original schemas and sealed by the migration record digests.
