# Wisdom Candidate Mining and Card Source Verification

## Result

The exact source catalog was reverified without modifying its bytes. The
verification receipt `ab1cbc7eb23382672e5a14c1483d04b827cc000b90237e0f1ab7759390ae02b2`
records:

- source SHA-256 `ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08`;
- 226,939 bytes before and after verification;
- exactly 160 rows and 19 fields;
- deck counts 28 / 30 / 42 / 24 / 36;
- 160 unique canonical row digests;
- contiguous Card IDs, ordered 0/2/4 anchors, catalog version `0.1`, no blank
  cells, no duplicate IDs/names/claims/protocols/lineages, and no unresolved
  dependency IDs.

Run the same read-only check with:

```bash
python3 -m hapa_wisdom_studio.cli verify-card-source /Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv
```

## Distinct truth layers

These records are deliberately not collapsed:

| Layer | Meaning | Authority |
| --- | --- | --- |
| Catalog v0.1 fields | Exact source claims and source workflow text | Immutable source custody |
| Output contract v0.2 | Studio-authored preserve and success-test operationalization | Curated workflow policy, never represented as recovered source text |
| Governance case | Immutable observation bound to one exact Card revision | Evidence only |
| Counterexample | A governance-case binding with explicit `counterexample` evidence role | Limits a proposal; does not rewrite a claim |
| Card revision | Append-only Card definition history | Current/routing authority only through Card governance |
| Wisdom candidate | Evidence-bound proposed learning | Candidate only; not a Card definition |
| Human candidate decision | Approve for separate authoring, reject, or defer | Candidate disposition only |

## Mining contract

`WisdomCandidateStore.propose` requires one exact Card revision, one or more
immutable Card-governance cases, at least one supporting case, explicit
supporting/counterexample roles, bounded proposed change text, a preserve note,
and a success test. Provider-model miners must name the exact provider, model,
and invocation. Human and deterministic miners are prohibited from claiming
provider provenance.

The stored proposal binds the Card-revision digest, catalog and catalog-row
digests, the Studio operational-contract digest when present, every case
digest, case type, truth status, and evidence role. Tables and decisions are
append-only and replay rechecks the source revision and every case binding.

## Human boundary

Only an actor identified as `human` or `human:*` can record a candidate
decision. `approved-for-separate-authoring` means exactly this: a person may
author a new immutable Card revision and then submit that revision to the
existing Card-governance process. The decision performs no Card-revision,
current-head, routing, canon, or external write.

The proposal and decision schemas are
`schemas/wisdom-candidate-proposal.schema.json` and
`schemas/wisdom-candidate-decision.schema.json`. Deterministic integrity replay
uses `schemas/wisdom-candidate-replay.schema.json`.

## Current adapter scope

The read-only catalog verification and candidate ledger are available through
the Python service boundary and CLI. Authenticated HTTP and browser surfaces
remain a later parity task; no hidden API or UI route is claimed here.
