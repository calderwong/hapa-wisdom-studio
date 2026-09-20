# Provider History Inventory and Pilot Workload

Report `4f5a779600644ad65939ec077981e50abdeb12abdcee0667252c3ead123af8fd` · tool `hapa-history-inventory/1.0.0`

This is a body-free local inventory. Presence means accessible evidence only; every provider retains `completeClaim=false`.

## Provider inventory

| Provider | Availability | Kind | Files | Conversations | Messages | Attachments | Bytes | Parser |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| chatgpt | accessible-unsupported | native-export-curated-subset | 6 | 374 | — | 2247 | 8,422,944 | not-implemented |
| claude | unavailable | not-found | — | — | — | — | 0 | unavailable |
| codex | supported-import | native-rollout-jsonl | 2277 | 2277 | — | — | 36,238,259,745 | implemented |
| gemini-antigravity | accessible-unsupported | local-database-protobuf-and-transcript-stores | 59 | 17 | — | — | 2,202,951,435 | not-implemented |
| grok | accessible-unsupported | browser-captured-export | 1 | 1 | 60 | — | 137,679 | not-implemented |
| hapa-native | supported-import | wisdom-studio-sqlite | 1 | 2 | — | — | 42,536,960 | native-store |
| hermes | accessible-unsupported | local-profile-sqlite-stores | 9 | 3486 | 31905 | — | 428,113,920 | not-implemented |
| windsurf | accessible-unsupported | trajectory-transcript-export | 52 | 51 | — | — | 2,803,365 | not-implemented |

## Bounded measured workload

| Stage | Seconds | Prompt / generated tokens | Peak Python allocation | RSS after | Disk delta | Valid-artifact rate |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| codex-structural-inspection | 0.072574 | not-applicable | 25036589 | 204128256 | 0 | 1.000 |
| temporary-database-setup | 0.015616 | not-applicable | 17973 | 204128256 | 1586016 | 1.000 |
| codex-append-only-import | 1.016731 | not-applicable | 65422379 | 231686144 | 92735784 | 1.000 |
| memory-replay | 0.259770 | not-applicable | 25525751 | 231686144 | 0 | 1.000 |
| live-provider-full-capability-probe | 66.863000 | unavailable | unavailable | unavailable | unavailable | 1.000 |
| live-exact-token-context | 0.072000 | 43 / 0 | unavailable | unavailable | unavailable | 1.000 |
| live-creative-actor | 3.427000 | 381 / 258 | unavailable | unavailable | unavailable | 1.000 |
| live-narrator | 4.729000 | 442 / 361 | unavailable | unavailable | unavailable | 1.000 |

## Expansion boundary

A larger run is not authorized by this report. The next step is a resumable, checkpointed pilot. Unsupported providers remain inventory-only until their own adapters and fixtures pass.

## Limitations

- Presence of a directory, database, transcript, or export is not a complete-provider-history claim.
- Only Codex and Hapa-native formats are currently implemented; unsupported sources were not imported.
- Workload timing is a single bounded sample and must not be described as a percentile or capacity guarantee.
- Linear estimates do not model provider-specific parsing, attachments, semantic inference, concurrency, thermal state, or retries.
- Raw conversation bodies, prompts, responses, source paths, credentials, and attachment bytes are excluded from this report.
