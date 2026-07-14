# Tool Authority

Tool Authority is the Studio's single fail-closed decision layer for actions that cross a role or tool boundary. It distinguishes six actions—`read`, `propose`, `branch`, `merge`, `publish`, and `external-mutation`—instead of treating every authenticated actor as equally powerful.

The policy is `hapa.tool-authority-policy.v1`. It is positive-only: a role/action/scope triple that is not present is denied. Unknown roles, actions, scopes, resource types, and operations are also denied. A valid authorization is necessary but never sufficient; the domain service must still enforce current-head, ownership, lineage, Card, provider, and schema checks.

## Authority model

- Human operators and creative directors may read, propose, and create branches in their declared internal scopes. Only these human roles may merge an exact proposal into the accepted head.
- Writer and revision roles may propose or branch only in the exact mode and revision-branch scopes granted to them. They cannot merge, publish, or perform external mutations.
- Card advocates, critics, developmental editors, storyboard artists, blind evaluators, and continuity/router roles are proposal-only in their declared scopes.
- Local system services may perform bounded internal reads, proposals, and revision-branch creation. They cannot merge, publish, or write externally.
- An unresolved identity has no grants.
- `publish` and `external-mutation` additionally require a fresh, one-time human authorization bound to the actor, role, action, scope, and exact target digest. That document cannot broaden the policy matrix.

The current integration places this boundary immediately before:

- all six mode executions (`propose` for Evaluate, Recommend, Storyboard, and Update; `branch` for Enhance and Generate);
- Avatar binding creation and disable revisions (`propose` only);
- partial-merge creation and revision (`propose` only);
- Rewrite Variant capture, exact-slot edit, and rollback proposals (`propose` only; any edit materialization still crosses the separate revision-branch authority);
- revision branch creation (`branch`), plus bounded branch-diff and rollback-proposal append (`propose`); each immutable proposal and lineage event links its exact authority record;
- accepted-head rejection (`propose`) and acceptance (`merge`);
- every Hermes POST used to start, approve, cancel, or timeout-cancel an Avatar run (`external-mutation`).

No Tool Authority receipt proves that a downstream operation succeeded. Its `externalMutationPerformed` field is always `false`; it records a decision made before dispatch. Domain receipts and Avatar events separately record what happened afterward.

## Exact body-free targets

Every decision binds `hapa.tool-authority-target.v1`, containing only:

- project, resource, subject, actor-role, Registry-agent, and external-node identifiers;
- one closed operation classification;
- expected-state, request-binding, and external-origin SHA-256 digests.

The caller may provide rich material while calculating `requestBindingDigest`, but that material is never persisted by Tool Authority. Manuscript text, prompts, rationales, credentials, remote request bodies, and private Avatar reasoning do not enter the authority ledger.

## Append-only audit

Every policy decision reaching this boundary appends `hapa.tool-authority-audit-record.v1`, whether the decision is `allow` or `deny`. Each record includes the actor, resolved identity classification, role, action, scope, policy version/digest, exact target, reason code, optional narrow human authorization, previous record digest, and its own record digest.

SQLite update and delete triggers make the ledger append-only. Records form one global sequence and hash chain. An exact idempotent retry returns the prior decision without adding a duplicate. Reusing an idempotency key for a different request appends a denied `authority-idempotency-conflict` decision. A one-time human authorization cannot be reused for another request.

`replay` recomputes the record, request, target, authorization, policy, and parent-chain bindings. `recover` is read-only: it reports invalid records and never repairs or rewrites history.

## API

Authenticated reads are themselves checked and audited.

- `GET /v1/tool-authority/policy`
- `GET /v1/projects/{projectId}/tool-authority/audit`
- `GET /v1/projects/{projectId}/tool-authority/audit/{recordId}`
- `GET /v1/projects/{projectId}/tool-authority/audit/{recordId}/replay`
- `GET /v1/projects/{projectId}/tool-authority/audit/recover`

The list route accepts only the single-valued filters `actorId`, `role`, `action`, `decision`, and `limit`. Project scope comes from the path and cannot be supplied or widened in a body.

The API intentionally has no generic “grant” or “dispatch” endpoint. Authority is evaluated inside the exact domain operation, preventing an inspection response from being reused as a capability or TOCTOU token.

## CLI

The same read surfaces are available locally:

```text
hapa-wisdom-studio tool-authority policy
hapa-wisdom-studio tool-authority list PROJECT_ID [--actor ID] [--role ROLE] [--action ACTION] [--decision allow|deny]
hapa-wisdom-studio tool-authority show PROJECT_ID RECORD_ID
hapa-wisdom-studio tool-authority replay PROJECT_ID RECORD_ID
hapa-wisdom-studio tool-authority recover PROJECT_ID
```

CLI reads are attributed to `requester:local-cli` unless an authenticated local actor is supplied with `--actor-id`.

## UI interpretation

The Studio panel shows the current default-deny policy, recent project decisions, resolved identity and role, action/scope, allow/deny state, exact resource target, policy version, and replay integrity. It never displays request bodies because none are stored. An `allow` badge means “this role may attempt this exact action”; it does not mean a branch was merged, content was published, or an external write completed.

## Published schemas

- `schemas/tool-authority-policy.schema.json`
- `schemas/tool-authority-target.schema.json`
- `schemas/tool-authority-resolved-identity.schema.json`
- `schemas/tool-authority-human-authorization.schema.json`
- `schemas/tool-authority-audit-record.schema.json`
- `schemas/tool-authority-audit-list.schema.json`
- `schemas/tool-authority-audit-replay.schema.json`
- `schemas/tool-authority-audit-recovery.schema.json`
