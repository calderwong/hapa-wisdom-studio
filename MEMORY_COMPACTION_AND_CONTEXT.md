# Memory Compaction and Context

The hierarchy is loss-aware and append-only. Exact occurrences and evidence
capsules remain available when `episode`, `phase`, `epoch`, and `root` nodes are
created. Every node binds its child IDs/digests, input snapshot, unresolved
issues, omission map, token accounting, and compiler lineage. Invalidation
appends forward lineage; it never edits or deletes an old node.

## Live evidence

The current live memory database contains 2,525 logical occurrences, 2,718
representations, 2,747 witnesses, 15 compaction manifests, 19 compaction nodes,
four invalidations with four replacements, one retrieval evaluation, and one
frozen inheritance packet. Replay, rebuild verification, and rollback
verification pass with zero writes.

Context compilation uses the exact target tokenizer for the qualified oMLX
Qwen3.8 path and omits whole artifacts with explicit reasons when the budget is
exhausted. A byte-only orientation packet remains truth-labeled as such; token
equivalence is never inferred. The exact inheritance packet binds identity,
knowledge cutoff, timeline, authority, root digest, source expansions, Card
revision, and model revision.

The retrieval evaluation compares root-only orientation with bounded expansion
to preserved exact sources. MWP-052 measured 11/11 answerable accuracy, 7/7
critical recall, 8/11 strict supported-claim precision, and 1/1 honest
abstention. Because 72.73% precision is below the provisional 98% threshold,
MWP-053 narrowed further work and did not authorize corpus-scale expansion.

Evidence: `docs/MEMORY_RECURSIVE_COMPACTION_2026-09-20.md`,
`docs/MEMORY_EXACT_INHERITANCE_PACKET_2026-09-20.md`, and
`reports/mwp-052-quality-scale/2026-09-20/README.md`.
