# Provider History Inventory and Workload Gate

Board card: `MWP-050`. Evidence captured 2026-09-20. The machine-readable
report is
`reports/memory-history-inventory/2026-09-20/provider-history-workload.json`,
digest
`4f5a779600644ad65939ec077981e50abdeb12abdcee0667252c3ead123af8fd`.
It is body-free, path-free, and explicitly sets `completeHistoryClaim=false`.

## Exact observed availability

| Provider | Observed evidence | Import state |
| --- | --- | --- |
| Codex | 2,277 regular native rollout JSONL files, 36,238,259,745 observed bytes. | Supported by `hapa.codex-rollout-parser.v3`; directory presence is not full-account proof. |
| Hapa-native | One supplied Studio database with 2 imports, 3,161 occurrences, and 6 memory artifacts. | Native store supported; the count covers that database only. |
| ChatGPT | One native-export-derived curated set: 374 Hapa-matched conversations, 2,247 asset files declared by the source manifest, 8,422,944 bytes in six curated evidence files, and 1,515,949,136 source bytes declared by the export manifest. | Accessible but unsupported. The 374 are a filtered subset, not the native export's total conversation count. |
| Gemini / Antigravity | 17 conversation databases, 8 protobuf files, and 34 transcript projections; 2,202,951,435 bytes across those 59 selected store files. | Accessible but unsupported. Files may overlap; bodies were not opened by inventory. |
| Hermes | Nine current non-snapshot SQLite history stores containing 3,486 session rows and 31,905 message/response rows; 428,113,920 store bytes. | Accessible but unsupported. Profiles may contain duplicate logical sessions; code, models, caches, and snapshots are excluded. |
| Windsurf | 51 trajectory summaries/transcripts represented by 52 export files and 2,803,365 bytes. | Accessible but unsupported. No role/tool/error/branch fidelity claim. |
| Grok | One captured conversation export with 60 messages (30 user and 30 assistant), 137,679 bytes. | Accessible but unsupported and explicitly not full history. |
| Claude | No source was supplied or verified in this inventory. | Unavailable. |

No unsupported source was parsed as Codex, and no missing provider is labeled
imported. Each provider row carries an opaque locator digest, privacy scope,
parser state, evidence basis, gaps, and `completeClaim=false`.

## Measured bounded pilot workload

The workload sample reused the approved Codex source from MWP-010: 11,513,790
bytes, 2,747 native events, 97 human/assistant messages, and zero attachment
references. Source content existed only in the temporary import database, which
was deleted at the end of the run.

| Stage | Wall time | Peak traced Python allocation | Process peak RSS after | Disk growth | Failures | Valid-artifact rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Structural inspection | 0.072574 s | 25,036,589 B | 204,128,256 B | 0 B | 0 / 1 | 1.000 |
| Temporary database setup | 0.015616 s | 17,973 B | 204,128,256 B | 1,586,016 B | 0 / 1 | 1.000 |
| Append-only import | 1.016731 s | 65,422,379 B | 231,686,144 B | 92,735,784 B | 0 / 1 | 1.000 |
| Replay | 0.259770 s | 25,525,751 B | 231,686,144 B | 0 B | 0 / 1 | 1.000 |

Deterministic inventory/import/replay stages use `tokens.state =
not-applicable`; the report does not invent token counts. It separately carries
the already sealed live provider measurements: a 66.863-second aggregate
capability probe with token data unavailable, exact-token context at 72 ms and
43 prompt tokens, creative actor at 3.427 seconds with 381 prompt / 258
generated tokens, and narrator at 4.729 seconds with 442 prompt / 361 generated
tokens. Peak memory and disk for those provider calls remain unavailable because
the original runtime receipts did not expose them.

## Pre-expansion estimate

The only parser-backed history extrapolation is Codex. A single-sample linear
byte estimate projects 3,200.038 seconds (about 53.3 minutes) and
300,082,309,325 bytes (about 279.5 GiB) for the 36.24 GB observed rollout set.
The report attaches a deliberately broad 0.5x–4.0x uncertainty range: roughly
26.7 minutes–3.56 hours and 139.7 GiB–1.09 TiB. This is not p95, does not model
deduplication or staged cleanup, and is not authorization for a full run.

All other providers remain `inventory-only; no adapter benchmark`, with no
fabricated time or storage estimate. MWP-051 must therefore run a checkpointed,
resumable, bounded Codex pilot before any expansion; additional provider pilots
require their own adapters, fixtures, fidelity checks, and measurements.

## Reproduction boundary

Run `python3 scripts/run_memory_history_inventory.py --help` for the explicit
local-source arguments. The tool emits
`hapa.provider-history-workload-report.v1`, validated by the closed schema at
`schemas/provider-history-workload-report.schema.json`. Reports exclude source
bodies, prompts, responses, raw provider output, credentials, attachment bytes,
and absolute paths. Inventory performs no provider invocation, canon mutation,
accepted-head mutation, or external writeback.
