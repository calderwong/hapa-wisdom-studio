# Deterministic Structured Perspective State

This note records the MWP-014 compiler and one bounded real-conversation pilot.
The compiler validates caller-supplied typed state against a qualified RGB
snapshot; it does not use another model, infer hidden psychology, or write
accepted project state.

## State contract

`hapa.structured-perspective-state.v1` has ten explicit categories: entities,
relationships, chronology, branches, goals, commitments, questions, risks,
decisions, and observations. An empty category is an honest empty projection;
it cannot silently disappear from the record. Each entry binds:

- a stable local and derived immutable ID;
- category-specific lifecycle status;
- knowledge and truth status;
- owner, source time, validity time, and JSON value;
- one or more exact Evidence Capsules;
- optional typed assertion and unresolved-conflict references; and
- an explicit transition-authority reference when the status claims a bounded
  transition such as accepted, active, completed, canceled, merged, ended, or
  superseded.

The compiler rejects fabricated or out-of-snapshot evidence, unknown assertion
or conflict references, category-invalid states, unbound transitions, identity
conflation, cross-realm/timeline inputs, and widened authorization.

## Perspective and authority

The record keeps `agentIdentityId`, branch-scoped `characterInstanceId`,
ephemeral `compilerExecutionId`, serving model revision, realm, timeline, canon
snapshot reference, knowledge cutoff, and candidate-compilation authorization
as separate fields. The three identity/execution IDs must be distinct. A local
agent reference is not claimed as a Registry identity.

Proposed changes and conflicts are separate typed arrays. Proposals remain
`candidate-not-applied`; conflicts remain unresolved, deferred, or
candidate-resolved. The host-stamped authority object denies proposal
application, accepted project-state mutation, accepted canon/manuscript
mutation, external publication, and Registry-identity claims.

CLI surfaces are:

```text
hapa-wisdom memory state-compile REQUEST
hapa-wisdom memory state-show STATE_ID
```

## Real pilot

The ignored v6 pilot database extends the clean v5 live RGB database without
modifying its source occurrences, capsule, typed reconciliation, receipts, or
qualification.

- RGB qualification: `memory-rgb-qualification-8bfdfa2201c7fda480de2e18`
- Structured state: `structured-perspective-state-ef5c949c223dcd60d38f6f93`
- Record digest: `07c62de3b3e1ec28782a67c92c1ec54d35b93d067d7a0a28e4fb4dca02b6b27d`
- Categories: 10, with one evidence-bound entry in each
- Candidate proposals: 1
- Unresolved conflicts: 1
- Accepted project-state mutations: 0
- Accepted canon mutations: 0
- Replay: clean
- SQLite integrity: `ok`

The selected evidence establishes only a named workflow occurrence and a small
typed reconciliation. Branch state, accepted commitments, external subscriber
acknowledgement, and accepted canon decisions remain explicitly unknown. The
pilot does not project unselected occurrences or convert Green's prose into
accepted facts.

The database and request stay ignored under `reports/memory-wisdom/`. Committed
evidence consists of the implementation, closed schema, tests, IDs, digests,
counts, and authority result—not private conversation bodies or model output.

## Remaining boundary

This slice creates immutable candidate snapshots. Recursive compaction,
ancestor staleness, source expansion, re-compaction diffs, and loss-aware
retrieval are MWP-015. A later state revision that claims a real lifecycle
transition must bind the relevant owner-defined transition authority; this
compiler never manufactures one.
