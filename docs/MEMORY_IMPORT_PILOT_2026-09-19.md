# Real approximately-100-message memory import pilot

Board card: `MWP-010`. Evidence captured 2026-09-19
(America/Los_Angeles). This is a private, append-only pilot, not a complete
provider-history claim.

Later structural inventory on 2026-09-20 found additional local exports and
stores that were not in this card's checked locations. The superseding
availability and workload snapshot is
`docs/MEMORY_HISTORY_INVENTORY_2026-09-20.md`; this earlier receipt remains
immutable evidence of what MWP-010 actually observed rather than being silently
rewritten.

## Source inventory

The inventory command returns structure and counts, never conversation bodies.
It excludes Codex subagents and environment-only synthetic user records from
candidate selection.

| Provider/source | Accessible evidence | Import state |
| --- | --- | --- |
| Codex native rollouts | 2,266 regular JSONL files inspected; zero parse failures; 21 non-subagent Hapa-relevant candidates contained 80–140 human/assistant messages. | Supported by `hapa.codex-rollout-parser.v2`. |
| Gemini Antigravity | Three local conversation stores were present: 17 database triplets plus four protobuf files in one store, and three protobuf files in each of two other stores. | Accessible but unsupported; no protobuf/database content was opened or imported. |
| Claude | No standard local project or application-support conversation directory was present. | Unavailable in the checked locations. |
| ChatGPT export | No native `conversations.json` or provider export archive was found in the checked application-support and Downloads locations. NotebookLM Takeout source copies are not treated as native ChatGPT conversation exports. | Unavailable as a native export. |

The selected source is identified privately as Codex session
`019f76c3-fb5f-73a0-8803-4eb7fc6267c0`, blob SHA-256
`0cde60c47ddf83fe7c3b250a28f0cec7f568664f90398e1bedb70f2068739fbf`.
Its topic is Hapa ecosystem documentation and publication. The absolute source
path and database remain in the ignored local evidence directory and are not a
portable identifier.

## Coverage receipt

| Measure | Observed |
| --- | ---: |
| Source lines / immutable occurrences / witnesses | 2,747 / 2,747 / 2,747 |
| Human-origin user messages | 9 |
| Assistant messages | 88 |
| Human + assistant messages | 97 |
| Synthetic environment-only user records excluded from 97 | 2 |
| Developer messages | 3 |
| Hapa-relevant human user / assistant messages | 5 / 38 |
| Custom tool calls / results | 429 / 429 |
| Function calls / results | 78 / 78 |
| Total tool calls / results | 507 / 507 |
| Encrypted reasoning placeholders | 551 |
| Attachment references | 0 |
| Task starts / completes | 8 / 8 |
| Compaction events | 4 |
| Credential redactions in normalized projections | 1 |
| Ambiguous source-time records | 0 |
| Duplicate logical occurrences in this import | 0 |

Source time spans `2026-07-18T19:46:23.817Z` through
`2026-07-18T23:05:28.321Z`. Every normalized occurrence records source order,
source time when present, ingestion time, native conversation/event identity,
role, event type, native call/turn parent when available, realm, authority
scope, representation digest, and record digest. The exact original JSONL bytes
are retained as one content-addressed private source blob. Available tool calls
and results are preserved in normalized typed occurrences; encrypted reasoning
is explicitly represented as unavailable rather than reconstructed.

## Verification

- Import ID: `memory-import-2a4bc6191b4014c21440e3bb`.
- Import record digest:
  `9277205e3140a82028f939a990d994cc80494ae99730a31d2af11616895db09f`.
- Re-import returned `idempotentReplay=true` and added no rows.
- Memory replay passed with one import and 2,747 occurrences.
- SQLite counts were one blob, one import, 2,747 occurrences, 2,747 witnesses,
  507 assistant-tool-call occurrences, and 507 tool-result occurrences.
- `PRAGMA integrity_check` returned `ok`.
- Six focused memory tests pass, including raw-byte preservation, role and tool
  counts, Unicode selectors, RGB independence guards, append-only triggers,
  inventory selection, CLI import, query, and replay.

## Truth boundary and gaps

- `completeClaim=false`; missing ranges are an empty list for this one native
  file, not proof that the provider's full account history is present.
- Zero attachment references means this selected source contains none. It does
  not establish general attachment support or absence elsewhere.
- The pilot preserves 97 human/assistant messages and all 2,747 native event
  records. It does not relabel tool events as conversational turns.
- Gemini, Claude, ChatGPT, and other provider formats are not silently coerced
  through the Codex parser. Unsupported and absent states remain explicit.
- This card establishes import and coverage only. Live Red/Blue/Green model
  execution, model-token packets, semantic accuracy, UI/API parity, and the
  remaining full-prompt milestones are still open.
