# Import Coverage

The current live import is `memory-import-5767a29ab89631781dde4aff`, provider
`codex`, parser `hapa.codex-rollout-parser.v3`, native conversation
`019f76c3-fb5f-73a0-8803-4eb7fc6267c0`.

- Human/assistant messages: 97.
- Native source events and immutable witnesses: 2,747.
- Logical occurrences: 2,525.
- Versioned representations: 2,718.
- Tool calls/results: 507/507.
- Witness-to-representation links: 2,747.
- Source blob: 11,513,790 bytes, content-addressed, local-private.
- Replay and SQLite integrity: passed.
- Repeat import: idempotent for the same source/parser/scope identity.

Codex history inventory observed 2,277 regular rollout JSONL files. ChatGPT,
Gemini, Grok, Hermes, Claude, and other sources were inventoried separately;
missing native-fidelity adapters or unavailable exports remain unavailable and
are not counted as imported. The imported pilot is not complete-provider or
full-account coverage.

Portable exports preserve opaque origin identity, record digests, timestamps,
collection counts, witness counts, and source-blob digest/media type/byte
count. They exclude raw/normalized bodies, absolute custody paths, and
credentials.

Evidence: `docs/MEMORY_IMPORT_PILOT_2026-09-19.md`,
`docs/MEMORY_IMPORT_HARDENING_2026-09-19.md`, and
`reports/memory-history-inventory/2026-09-20/provider-history-workload.md`.
