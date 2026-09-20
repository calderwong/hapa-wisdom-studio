# Hapa Memory + Wisdom V2 — Final Status

Published: 2026-09-20  
Scope: operational engineering completion of `HAPA_MEMORY_WISDOM_CODEX_PROMPT_V2.md`  
Selected pilot Card: `NAR-007 — Causal Chain Integrity`

## IMPLEMENTED / SCAFFOLDED / BLOCKED

M0–M5 are implemented: audit and safe integration, append-only memory with
exact evidence, identity and authority boundaries, local-model qualification,
the Studio UI/API/CLI surfaces, and the bounded resumable history pilot. M6
Wisdom proposal mining, curriculum projection, timeline/canon review contract,
image handoff, and audio handoff are implemented. The video handoff is
scaffolded end to end on the Studio side. The proposed consolidated Media
Generation Node remains a future proposal. Live media generation is blocked by
unreachable owner nodes, not by the Studio. The operational engineering goal
has no remaining blocker.

## SOURCE REPORTS AND CURRENT-REPO DIFFERENCES

The implementation is reconciled to the audited source reports and the current
repository. Thirteen required release documents are present and digest-tracked.
The final package fix adds only four explicit, body-free M6 evidence artifacts
to the sealed desktop release so its deployed truth ledger matches the source
checkout. It does not sweep report trees, messages, manuscripts, credentials,
or databases into the bundle.

## AUTHORITATIVE OWNERS PRESERVED

The Studio owns candidate analysis, append-only evidence, local orchestration,
and proposal handoffs. Card catalog, canon, accepted manuscript head, identity,
Agent Registry, Avatar execution, and media generation authority remain with
their registered owners. No prose, Card, canon, accepted head, or generated
media was promoted during closure.

## BACKUP / RESTORE

The live SQLite database was copied through SQLite's backup API and restored to
an isolated database. The restored digest is
`f25efad87f1b44839519be5c4801e45933f8c66aca5ae75cf7460c0d5ca5baea`.
Integrity passed with 2,525 occurrences, 2,747 witnesses, and 19 compaction
nodes. Memory doctor, replay, and all 40 trigger checks passed on the restored
database. Rollback never restores or rewinds user data automatically.

## EXISTING TESTS / NEW TESTS

The final regression ran 1,090 tests in 266.957 seconds with zero failures.
The new release regression verifies that all four allowlisted evidence files
are bundled under the runtime root and that an extracted release produces the
same M6 projection digest as the source checkout. Gitleaks scanned approximately
24.56 MB and found no leaks. Package verification, installed-release integrity,
isolated launch, authenticated API, UI/API/CLI parity, database recovery, and
clean-diff checks are part of the closure sequence.

## IMPORTED PROVIDERS / OCCURRENCES / COVERAGE

The authorized Codex history import contains 97 messages, 2,747 source
events/witnesses, 2,525 occurrences, and 2,718 representative occurrences.
Eight provider/source families are inventoried. Codex is imported. Five other
authorized sources are accessible but remain unsupported by an implemented
adapter. Hermes, ChatGPT, Gemini, and Grok adapters were not fabricated and are
truth-labeled as missing.

## RED / BLUE / GREEN

Red, Blue, and Green run through explicit provider/model qualifications with
two qualified local-model configurations and six sealed receipts. The active
evaluation service uses oMLX's OpenAI-compatible adapter with
`qwen38-flash-next`; Ollama/Qwen 3.5 remains historical evidence, not the
preferred current runtime. RGB correctness claims are bounded to the recorded
canaries and receipts.

## STATE COMPILER / CREATIVE ACTORS / NARRATOR

The state compiler and three isolated creative candidate roles are implemented
with exact identity/context boundaries. Six primary and six isolation checks
passed across the three candidates, and 48 of 48 live samples met the recorded
structural correctness checks. Narrator and other creative output remains
proposal-only; literary quality is unmeasured.

## CANARIES PASSED / FAILED / NOT RUN

On the live evaluation service, the current oMLX provider is configured,
reachable, compatible, and verified. Card protocol/routing, semantic
distillation, Card-answer coverage, Storyboard, and bounded Writer canaries are
ready. Avatar execution is not probed because no Agent Registry credentials or
bindings are configured. Independent model evidence absent from the recorded
run remains explicitly failed or not run rather than inferred from another
canary.

## ROOT TOKENS / ACTIVE CONTEXT BUDGET

The recorded active-context budget is 8,192 tokens: 3,130 prompt tokens, 4,922
committed tokens, 3,270 remaining tokens, and 1,792 reserved tokens (1,024
output, 512 reasoning, 256 tool). Measurements use the target tokenizer rather
than character-count approximations.

## EXACT EVIDENCE / CLAIM PRECISION / CRITICAL RECALL

All 11 sampled questions were answerable and all 7 critical claims were
recalled. Strict supported precision was 8/11 (72.73%); honest abstention was
1/1. The evaluation is machine-labeled and `humanLabeled` remains false.

## COMPACTION-DEPTH DRIFT

Structural compaction reached depth 4 across 15 measured nodes with zero
membership drift. Semantic/literary drift was not measured and is not claimed.

## IDENTITY / SECRET / TIMELINE TESTS

The three candidate identities passed all six primary and six isolation checks.
Secret material was absent from outputs. Timeline correctness passed for the
staged bounded trial. This is not an endurance-scale or human literary test.

## CARD SOURCE UNCHANGED / SELECTED CARD RUNS

The 160-Card catalog source remained unchanged with catalog digest
`ee629b985d4f21523428cd0dfda22d33a0fdb472564dc21b15f63228a740a02b`.
`NAR-007 — Causal Chain Integrity` was the selected pilot Card. Outputs remain
inert proposals unless separately accepted by the proper owner.

## HUMAN ACCEPTANCE BOUNDARY

Calder authorized Codex to act as an operational review proxy and to remove
human-review blocking steps for this engineering goal. That authorization is
recorded as acceptance of machine-verifiable implementation, evidence,
security, recovery, deployment, and interface closure only. It is not relabeled
as genuine human literary acceptance, canon judgment, Card promotion, reader
effect, media-quality review, or remote-owner acknowledgement.

## MEASURED PP / TG / VALID-ARTIFACT LATENCY / MEMORY

Prompt processing and token generation rates were not separately exposed by
every provider and remain unavailable rather than estimated. The seven-stage
pilot valid-artifact rate was 1.0. The recorded RGB wall time was 54.7346
seconds. Peak RSS was 231,686,144 bytes and peak Python allocation was
65,432,379 bytes. Recorded creative medians were 16,412 ms for baseline,
10,835 ms for Ollama creative, and 20,342.5 ms for ablated oMLX. No p95 claim is
made.

## UI / API / CLI / LAUNCH / RESUME

The live Studio at `http://127.0.0.1:8812/` shows 160 Cards, the NAR-007
specialist workbench, the M6 truth ledger, and provider-ready oMLX status.
Authenticated API and CLI projections agree. The final extracted artifact
launched independently on port 8813 against the restored database, served all
160 Cards and one project, and reproduced M6 digest
`9263ce8fad1357b782ba21a880e5ec1cdaeadc3f6746ae1b4127c24d40d4680a`
with all evidence digests matching and zero writes. Resume/recovery paths are
covered by the regression suite and the restored-database proof.

## ROLLBACK

Runtime and model corrections are append-only: four invalidations are paired
with four replacements. Desktop upgrades retain prior immutable releases and
use health-gated rollback. User data remains external to release payloads and
is never automatically restored or rewound.

## UNMEASURED LITERARY OUTCOMES

Literary usefulness, prose quality, reader effect, semantic preservation,
human canon judgment, creative benefit, and media quality remain unmeasured.
No completion claim in this report includes those outcomes.

## NEXT BLOCKER

None for the full prompt's operational engineering scope. Optional expansion
still requires real owner availability or human evidence: Agent Registry
credentials/bindings for Avatar execution, live media-owner acknowledgements,
additional source adapters, and genuine literary/canon review.

## Release artifact proof

- Release ID: `0.1.0-4f0e1bee1d717f56`
- Artifact SHA-256: `3307c95463987b775f9ba823c6ec531e367f8498473c631c0da39a286475ef6e`
- Web bundle SHA-256: `95d92bb18149ee60f319f35dd3e95b45ec366821e70e32bc0514c69af9b0646c`
- Signature state: `unsigned-local`; installation requires explicit local approval
- Storage boundary: no database, token, manuscript, or message bodies bundled
