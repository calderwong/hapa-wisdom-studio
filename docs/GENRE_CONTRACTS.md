# Versioned genre contracts

The genre-contract domain records the promises a work makes to readers, how
those promises will be fulfilled, transformed, subverted, deferred, or left
unknown, and the dangers created by those choices. Every contract identity is
permanently bound to exactly one project and one manuscript version. A contract
for a later manuscript version is a new identity, so evidence and conclusions
from one text can never silently drift onto another.

This module is an isolated domain capability. It does not add an HTTP route,
CLI command, browser control, manifest claim, or automatic analysis mode.

## Contract contents

A revision is a complete immutable snapshot containing:

- one primary genre and up to eight explicitly rationalized secondary genres;
- one or more reader expectations classified by category and importance;
- an explicit treatment for every expectation: `fulfill`, `transform`,
  `subvert`, `defer`, or `unknown`;
- explicit dangers, triggers, mitigations, and evidence state;
- first-class intentional-subversion records with author intent, an alternative
  promise, observable success signals, and linked dangers;
- exact evidence records with source and observation-provenance bindings;
- deterministic diagnostics and a sealed record digest.

Evidence states are `supported`, `conflicting`, or
`insufficient-evidence`. Supported or conflicting claims require evidence.
Insufficient evidence requires a written evidence gap; the system never invents
a quotation to fill it.

## Intentional subversion is not failure

`subvert` is a first-class expectation treatment, not a failed `fulfill`. Every
subverted expectation must have exactly one intentional-subversion record that
states the alternative promise and observable success signals. The record has
no pass/fail or automatic outcome field. Diagnostics preserve this fixed policy:

`intentional-subversion-is-a-distinct-treatment-evaluated-against-its-alternative-promise-never-an-automatic-failure`

This does not guarantee that a subversion succeeds. It means a later evaluator
must assess the chosen alternative promise and its reader effects instead of
marking departure from the baseline convention as failure by definition.

## Exact evidence and provenance

Every claimed v1 evidence item is bound to the same project/manuscript version
as the contract. The binding contains the immutable manuscript digest, exact
Unicode offsets, exact quote, quote digest, and a sealed evidence digest. On
append and replay, the store recomputes the manuscript digest and requires the
stored text at `[startOffset:endOffset]` to equal the quote exactly.

Evidence also has a closed observation-provenance binding: observation ID,
participant type, actor ID, method, timestamp, and nullable execution
provenance. Human observations are truth-labeled as attributed but not
independently verified. A human cannot claim provider execution.

Typed provider/model/invocation IDs are not proof. Standard provider-model
evidence fails closed because the store has no trusted invocation ledger by
default. A host may inject a read-only verifier; acceptance then requires one
exact sealed attestation bound to purpose, project, manuscript version,
evidence, observation, actor, provider, model, invocation, manuscript digest,
and quote digest. The stored attestation is digest-bound and replayable. It
establishes provider-model evidence provenance only, never Avatar identity.

V1 deliberately accepts only exact manuscript-version excerpts. External
studies, reader interviews, Source Registry entries, and Wisdom Card revisions
need an immutable source resolver before they can become evidence; a label or
URL alone is not sufficient.

## Append-only lineage

`GenreContractStore` creates two tables when first instantiated:

- `genre_contracts` stores the immutable project/version identity;
- `genre_contract_revisions` stores a linear optimistic-parent chain of sealed
  snapshots.

Database triggers reject update and delete operations. Each append binds a
caller-stable request ID and idempotency key, exact parent revision ID and
record digest, source manuscript digest, event record, actor, and timestamp.
Exact idempotent retries return the existing revision; key reuse with different
material and stale parents fail closed.

`get`, `history`, and `list` read sealed records. `replay` reconstructs every
request and record digest, verifies the parent chain, exact source spans,
provider attestations, project/version ownership, and event binding. `recover`
runs replay for every project contract and performs no writes. Store version:
`hapa-genre-contract-store/1.0.0`.

## Authority boundary

Every request, record, event, replay, and recovery carries the same hard-coded
authority. The layer is proposal-only, not canon; decision state is always
`proposed`; promotion is forbidden; and human review is required. The module
cannot write prose or canon, create a manuscript version, accept a proposal, or
request or perform accepted-head movement. Appending or replaying a contract
does not move the accepted manuscript head.

## Machine contracts

- `schemas/genre-contract-append-request.schema.json`
- `schemas/genre-contract.schema.json`
- `schemas/genre-contract-replay.schema.json`
- `schemas/genre-contract-recovery.schema.json`

All object shapes are closed. Runtime validation additionally enforces sorted
unique identities, bidirectionally exact evidence links, one-to-one subversion
coverage, optimistic lineage, database ownership, exact source bytes, and
digest agreement.

## Later integration hooks

The next release batch can add adapters without changing the domain contract:

1. Instantiate `GenreContractStore` from the shared Studio database and expose
   `build_append_request`, `append`, `get`, `history`, `list`, `replay`, and
   `recover` through authenticated project-scoped API/CLI surfaces.
2. Derive `actorId` from the authenticated operator rather than accepting an
   untrusted client identity at an adapter boundary.
3. Supply a trusted provider-provenance verifier backed by a sealed invocation
   ledger before allowing provider-model evidence.
4. Add immutable resolvers for Source Registry/Card revisions and versioned
   human-reader study records before expanding `sourceType` beyond
   `manuscript-version`.
5. Let the future reader-effects domain reference a sealed genre-contract
   revision and evaluate its alternative promises without gaining canon,
   rewrite, or accepted-head authority.

Focused domain, lineage, evidence, provider-truth, authority, replay, schema,
and documentation checks live in `tests/test_genre_contract.py`.
