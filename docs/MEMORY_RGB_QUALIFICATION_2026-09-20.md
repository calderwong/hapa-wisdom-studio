# Memory Red / Blue / Green Qualification

This note records the MWP-013 implementation and one bounded live pilot. It is
evidence of a candidate-memory role path, not production readiness, general
model quality, or a canon decision.

## Contract

`memory rgb-qualify` freezes exact occurrence, evidence-capsule, and optional
typed-reconciliation records into one digest. Red and Blue receive that same
snapshot in separate provider executions and cannot see one another's result.
Green receives the same snapshot plus the two sealed results and must bind both
exact execution IDs.

Every role must return non-empty handling for evidence, contradictions, goals,
risks, emotions, decisions, and omissions. `unknown` and `omitted` are valid
epistemic outcomes, but each item remains anchored to the capsule that bounds
the search. Closed validation rejects unknown fields, unknown capsules, missing
dimensions, unsupported dispositions, and unbound peers.

The model result has no certification field. Trusted code checks live
execution, same-snapshot use, independent Red/Blue execution IDs, exact Green
peer binding, all dimensions, provider version, and immutable model revision.
Only then does it append three candidate artifacts and one qualification.
Canon, accepted manuscript, external publication, and self-certification are
all denied.

## Failure behavior

Every attempted role gets an append-only receipt. If a provider is unavailable
or its output fails the closed contract, the run raises
`memory_role_unavailable`, writes a sanitized failure receipt, and writes no
qualification. Candidate artifacts are delayed until all three live calls have
completed, so a failed Green cannot leave a partially wired RGB artifact graph.

An earlier v4 live attempt on 2026-09-20 was correctly rejected because Red marked
a goal supported but omitted its evidence reference. That attempt remains as a
failed immutable receipt with error code `memory_role_contract_invalid`; it was
not edited or erased.

## Live pilot

- Provider: `ollama-local`, runtime `0.34.2`, adapter `ollama-native` `1.3.3`
- Model: `hf.co/mradermacher/G4-MeroMero-26B-A4B-it-uncensored-heretic-i1-GGUF:Q4_K_M`
- Model revision: `sha256:180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab`
- Frozen snapshot: `90af14ffa453159d5c7b3d17882cdcba8c5a45ea3be62301265545991bd20c08`
- Qualification: `memory-rgb-qualification-8bfdfa2201c7fda480de2e18`
- Qualification record digest: `e8ffe022ce76db8b02628f6dc187b09bc0b145804f7bf49b0ad6564063e37f15`
- Successful receipts: Red `memory-role-receipt-2048655f03d2a48d8447b222`, Blue `memory-role-receipt-ec25fd9fd2fa177c2c736d90`, Green `memory-role-receipt-a2a98dc9d1682305ebc2ef30`
- Candidate artifacts: Red `memory-artifact-a8673d2a10755370c3b45cb0`, Blue `memory-artifact-f472e90af90ec33cc11381f0`, Green `memory-artifact-d3518de113d7576d0ce2526f`
- Replay: clean, with 3 self-auditing successful receipts, 1 qualification, and 3 artifacts
- SQLite integrity: `ok`

The pilot database remains ignored under `reports/memory-wisdom/`; private
occurrence bodies and model results are not committed. This repository records
only hashes, IDs, bounded counts, schemas, code, and the verification outcome.

## Surfaces and remaining boundaries

CLI surfaces are `memory rgb-qualify REQUEST` and
`memory rgb-qualification-show QUALIFICATION_ID`. The durable schemas are
`hapa.memory-role-result.v1`, `hapa.memory-role-receipt.v1`, and
`hapa.memory-rgb-qualification.v1`.

The Studio process is healthy, but its saved default provider model remains the
absent `qwen3.5:27b`; therefore the global readiness endpoint honestly remains
degraded. General provider selection, LM Studio support, capability-specific
canaries, UI/API parity, benchmarks, adversarial testing, and broader pilots
belong to later board cards.
