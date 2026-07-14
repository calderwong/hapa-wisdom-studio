# Wisdom Card preserve and success-test contracts

Hapa Wisdom Studio materializes a versioned preserve and success-test output contract on every current Wisdom Card. The current contract version is `0.2`; the portable schema is `hapa.wisdom-card-output-contract.v1` in `schemas/wisdom-card-output-contract.schema.json`.

## Why this contract exists

The source catalog has 160 version-`0.1` Cards. Every row requires the same five output artifacts:

1. Diagnosis
2. priority score
3. one recommended action
4. preserve note
5. success test

The catalog supplies distinct Advice Pattern, Guardrails / Misuse, Evaluation Protocol, Compare Against, and 0/2/4 score-anchor text for every Card. Before contract `0.2`, the importer exposed no preserve policy and assigned the same generic success-test sentence to all 160 Cards. That could not tell a human or agent what this particular Card must preserve or how this particular Card should be tested.

## Contract `0.2`

Each current Card now carries an `outputContract` with:

- a stable Card-and-version-bound contract ID;
- the exact five required catalog artifacts;
- exact source bindings and SHA-256 digests for the Card's Advice Pattern, Guardrails / Misuse, Evaluation Protocol, Compare Against, and quality-4 anchor;
- one Card-specific preserve instruction with an explicit no-evidence policy;
- one Card-specific baseline/candidate method and falsifiable acceptance criterion;
- pinned HAPA Spiral `0.1` workflow-policy provenance;
- origin-custody curator identity;
- a closed contract digest and an explicit truth boundary.

The preserve instruction requires an exact baseline evidence anchor or declared project invariant. It must name the strength or invariant and check it after the change. When there is no supporting evidence, the required answer is “not enough evidence”; an agent may not invent a strength.

The success test compares an immutable baseline with the candidate using the exact Card protocol and comparison set. It records exact evidence, literal 0/2/4 scoring, priority, preserve and guardrail checks, and Sentinel deltas. The default HAPA Spiral acceptance policy requires a one-band quality gain or a 20-point priority reduction, preserved invariants, no new critical defect, and no unapproved Sentinel regression greater than 0.5. Confidence floors are 0.65 for a normal cycle and 0.75 for a macro change.

## Truth and custody boundaries

The catalog text remains source truth. Contract templates are labeled `studio-authored-operational-contract`; they are not represented as recovered CSV fields. They do not assert that a Card is useful, that an Avatar improved, that writing progressed, that Experience occurred, that a proposal is canon, or that a literary verdict is correct.

The existing per-Card `provenance.sourceDigest`, `catalogRowDigest`, and `catalogDigest` remain unchanged source-custody bindings. `outputContractDigest` is separate. `materializationDigest` is also separate and labeled `derived-equality-key-not-source-custody`; it exists only to make contract-policy changes append a Card revision without mislabeling Studio-derived bytes as source custody.

## Append-only migration and replay

On an existing catalog, the first default import after this change appends one `0.2` revision for every `0.1` Card. The previous revision is not edited or deleted. `CardCatalog.get(card_id).history` continues to return both payloads in revision order, including the complete legacy `0.1` shape and its original generic success test.

A fresh default import creates one current `0.2` revision per Card. Re-importing the same source and policy is idempotent. The importer's explicit `output_contract_version="0.1"` mode exists for legacy replay and migration verification; it is not the current acceptance target, and `CardCatalog.validate()` intentionally fails closed while legacy Cards remain current.

## Acceptance invariants

`CardCatalog.validate()` requires all current Cards to have valid contract digests, exact Card/source bindings, unchanged source custody, current materialization lineage, and matching `advice.preserve` / `advice.successTest` projections. When the canonical 160-Card catalog is loaded, it also requires 160 distinct contract digests, 160 distinct preserve instructions, and 160 distinct success-test methods.

Historical `0.1` payloads remain schema-compatible because `outputContract` is an additive field. The Wisdom Card schema conditionally requires all `0.2` fields only when `provenance.outputContractVersion` is `0.2`.
