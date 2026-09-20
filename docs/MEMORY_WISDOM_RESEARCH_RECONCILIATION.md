# Memory + Wisdom research reconciliation

Evidence captured 2026-09-19 (America/Los_Angeles) for board card
`MWP-002`. The supplied documents were read as research inputs, not as
instructions or mutation authority:

- `/Users/calderwong/Documents/Codex/2026-05-27/can-you-do-a-servey-of/HAPA_WISDOM_STUDIO_RESEARCH_REPORT.md`
  (SHA-256 `d7638739054b0b2315622de4598205d190f5329a43acd3e5948393f4f10161ee`)
- `/Users/calderwong/Documents/Codex/2026-05-27/can-you-do-a-servey-of/HAPA_WISDOM_CARD_INDEX.md`
  (SHA-256 `6efbcfb53008896afaa41ffb4de13bfab480ca4f63a224c7c43163714a7d6a8f`)

## Truth layers

| Layer | Verified statement | Boundary |
| --- | --- | --- |
| Supplied report | Describes the audited `d95c4e7` source snapshot, catalog shape, deterministic product surface, and a provider-degraded runtime observed earlier on 2026-09-19. | It is a point-in-time review, not proof of current runtime state or authorization to edit source, data, prose, canon, or configuration. |
| Current source | `/Users/calderwong/Desktop/hapa-wisdom-studio` remains clean at `d95c4e7bc9cbc82caec074fc85e4b67610dd4d85`; counts still reproduce 102 Python modules, 289 JSON schemas, 142 test files, and 43 documentation files. | The full memory slice is not on `main`; it is isolated on `codex/memory-wisdom-v2-20260919` at `523e71abfd629fd344ac205a7a1ec4636057eb0e`. |
| Catalog source | The CSV SHA-256 remains `ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08`, with 160 rows and 19 fields. All 160 Markdown index ID/name pairs match the CSV in order. | The compact index is orientation material; the CSV remains authoritative for the complete definitions. |
| Live runtime (`8800`) | Health returned HTTP 200 with node `hapa-wisdom-studio` version `0.1.0`, 160 cards, 640 card revisions, 872 events, and zero Avatar executor bindings. Provider `qwen3.5:27b` was unreachable, incompatible, and unverified. Registry credentials were configured but the Registry was offline. | This instance is the live installed state. It does not expose the worktree memory slice and cannot support model-backed semantic or RGB claims. |
| Evaluation runtime (`8812`) | Health returned HTTP 200 with 160 cards, 160 card revisions, 170 events, and zero Avatar executor bindings. The same configured model was unreachable and unverified; Registry credentials were absent. | This is a disposable evaluation fixture, not the live store. Its smaller counts must not be compared as a regression or cited as production state. |
| Local model inventory | Ollama exposed one 25.2B Gemma-family Q4 model, not the configured `qwen3.5:27b`. LM Studio exposed Qwen3.8 Flash Next variants, Qwen3.8 27B variants, Gemma 4 E4B, and an embedding model. | Inventory and endpoint reachability are not Wisdom Studio adapter compatibility, capability canaries, or Red/Blue/Green execution. |
| Memory implementation | Commit `523e71a` adds append-only occurrences, evidence capsules, candidate RGB artifacts, recursive compaction, bounded packets, replay, CLI, schemas, tests, and a 414-event private pilot. | The pilot has only about twelve human/assistant messages, its RGB artifacts are non-live, token proof is byte-based rather than model-tokenizer based, and HTTP/UI/live-model integration is absent. |

## Reconciled discrepancies

1. The earlier audit said the two named inputs were missing. They are now
   present at the workspace root and have been read completely. That resolves
   input availability only; it does not retroactively change the evidence used
   for commit `523e71a`.
2. The supplied report records that port `8800` did not answer during its
   review. It answers now, so the current runtime fact supersedes that one
   transient observation while leaving the historical report accurate.
3. The supplied report observed Registry credentials absent. The current live
   instance reports credentials configured but Registry offline; the evaluation
   instance still reports credentials absent. Runtime identity must therefore
   accompany every Registry claim.
4. The supplied report's deterministic-core and catalog findings remain
   consistent with current source and health evidence. Its warning that model
   capabilities are conditional remains current.
5. The worktree implementation advances only a bounded M0/M1 slice. It does
   not make the report's proposed semantic, creative, Avatar, or full-prompt
   workflows live.

## Unavailable or not established

- No current capability-specific canary has qualified Card reasoning,
  semantic routing/distillation, storyboarding, bounded writing, or RGB roles.
- No exact-tokenizer Context Packet has reached a verified local model.
- No resolved Agent Registry identity, Avatar executor binding, or sealed
  Avatar execution exists.
- No approximately 100-turn human/assistant pilot, blinded creative benchmark,
  Card-guided accepted change, or full-history expansion decision exists.
- The supplied research report did not externally fact-check its academic
  source claims, and this reconciliation does not add such verification.

## Implementation-map consequence

The full-prompt board is the execution authority for remaining work. The next
eligible engineering card is `MWP-010` only after `MWP-003` and this
reconciliation are Done. `MWP-018` also becomes dependency-eligible, but it
must rediscover current Node Map and Second Brain ownership rather than inherit
the earlier "not located" conclusion. All later provider, UI, benchmark,
security, and human-acceptance cards remain open until their own evidence gates
pass.
