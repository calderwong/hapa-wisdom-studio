# Audit

Audit date: 2026-09-19 (America/Los_Angeles). Baseline commit:
`d95c4e7bc9cbc82caec074fc85e4b67610dd4d85`.

## Release reconciliation — 2026-09-20

The baseline below is retained as a historical observation, not current
runtime truth. The current primary Apple-Silicon runtime is oMLX, with exact
live receipts for Qwen3.8 Flash Next plus independent oMLX, LM Studio, and
Ollama comparison artifacts recorded in `MODEL_ROLE_QUALIFICATION.md`.

M0 through M6 implementation is complete. The live memory database passes
SQLite integrity, 40/40 append-only trigger checks, deterministic replay,
body-free portable export verification, rebuild-input verification, and
append-only rollback verification with zero writes. The final pre-release
regression before this reconciliation passed 1,085 tests. The required release
documents, current endpoints, receipts, recovery procedures, and explicit
not-tested axes are reconciled by MWP-072; MWP-073 owns final regression,
package/deployment smoke, clean-diff proof, and completion review.

Calder authorized Codex as an operational-review proxy. That authority closes
machine-verifiable engineering gates only and is never evidence of genuine
human literary acceptance, canon judgment, reader effect, media quality,
creative benefit, Card governance, or remote-owner acknowledgement.

## Inputs and discrepancies

- The requested implementation brief was read in full.
- At implementation time, `inputs/HAPA_WISDOM_STUDIO_RESEARCH_REPORT.md` and
  `inputs/HAPA_WISDOM_CARD_INDEX.md` were not present in the attachment folder,
  live repository, or Spotlight index. They were not reconstructed from the
  brief and did not inform commit `523e71a`.
- The two supplied documents later appeared at the workspace root and were
  read completely on 2026-09-19. Their point-in-time claims, current source,
  current live/evaluation runtimes, and unavailable evidence are separated in
  `docs/MEMORY_WISDOM_RESEARCH_RECONCILIATION.md`.
- The canonical catalog exists at the reported Desktop location. It has 160
  rows, 19 fields, and SHA-256
  `ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08`,
  exactly matching the brief.
- The live repository is still at the report's reviewed commit and was clean
  before the isolated worktree was created.

## Machine and storage

- Apple M3 Ultra; 549,755,813,888 bytes physical memory (512 GiB).
- macOS 26.2 (25C56), arm64 host.
- Data volume: 7.3 TiB total, 7.1 TiB used, 126 GiB available during the
  privileged host check.
- Python environments: system 3.9.6 and Studio venv 3.11.14.

## Live services and models

- Wisdom Studio answered at `127.0.0.1:8800`; 160 Cards are loaded.
- Ollama answered at `127.0.0.1:11434` with one installed 25.2B Gemma-family
  Q4 model. Studio is configured for absent `qwen3.5:27b`, so every semantic
  provider capability is degraded and unverified.
- LM Studio answered at `127.0.0.1:1234` with Qwen3.8 Flash Next (two variants),
  Qwen3.8 27B (4-bit and 8-bit), Gemma 4 E4B, and an embedding model. The
  current Studio has no LM Studio adapter.
- No service answered at the checked oMLX-compatible port 8000.
- Hermes desktop and a llama.cpp server process were running, but Wisdom Studio
  has zero executor bindings. Agent Registry is enabled but disabled at runtime
  because credentials are absent. Neither counts as Avatar participation.
- Existing model storage was inventoried without download: Ollama 16 GiB,
  Hugging Face cache 133 GiB, and LM Studio 260 GiB.

## Backup and test baseline

- A SQLite Online Backup API snapshot was written to the timestamped report
  directory (ignored by Git). SHA-256:
  `c57c7dacfdb43a6ab365f0fd576fb78facc3d16f2a3c4ef856a5043b613a2ff9`.
- A temporary restore reported `PRAGMA integrity_check=ok` and 81 tables.
- The unchanged suite passed: 930 tests in 227.065 seconds. A prior sandboxed
  run produced 180 loopback permission errors; these disappeared with local
  socket permission. A worktree-only catalog symlink was required to reproduce
  the live repository's sibling-source layout.

## Capability map

| Capability | State | Evidence |
| --- | --- | --- |
| Deterministic Studio core | `live_executed` | live `/health`; full suite pass |
| Catalog source/import | `live_executed` | digest and 160 x 19 shape verified |
| Card protocol/routing provider | `configured` | selected model absent; current canary false |
| Semantic distillation provider | `configured` | adapter exists; current canary false |
| LM Studio inference | `live_executed` | model inventory endpoint answered; not integrated with Studio |
| Agent Registry | `configured` | endpoint known; credentials unavailable |
| Avatar executor | `implemented` | zero bindings; not probed |
| Experience-to-recursive-memory | `unavailable` at baseline | no owner/module found |
| Creative inheritance benchmark | `unavailable` at baseline | named creative checkpoints not found |

## Change plan

1. Add a minimal append-only memory owner with closed validation and exact
   Unicode code-point evidence selectors.
2. Import a bounded provider export into immutable occurrences and witnesses.
3. Accept independently produced Red and Blue candidates, validate their exact
   evidence, reconcile a Green proposal, and compact child artifacts without
   discarding originals.
4. Compile budgeted inheritance/context manifests with identity, authority,
   timeline, knowledge, and omission boundaries.
5. Expose and test the first slice through the CLI. API/UI parity and live model
   qualification remain later gated work, not implied by this slice.

## Follow-up real-message pilot

The post-baseline `MWP-010` pass inventories native Codex rollouts without
returning bodies, excludes subagents and synthetic environment-only records,
and imports one Hapa conversation containing 97 human/assistant messages. The
2,747-line source is preserved byte-for-byte and projected into 2,747 immutable
occurrences plus witnesses, including 507 typed tool calls and 507 results.
Coverage, limitations, digests, idempotent replay, and unavailable provider
formats are recorded in `docs/MEMORY_IMPORT_PILOT_2026-09-19.md`.

## Evidence and epistemic reconciliation hardening

`MWP-012` upgrades the first capsule contract to `hapa.evidence-capsule.v2`.
Text selectors bind exact Unicode code-point spans; data selectors bind exact
RFC 6901 paths by canonical value digest. Both seal owner, immutable occurrence,
occurrence and representation revision digests, transformation version, actor,
source time, realm, timeline, and access scope. Current representation is the
default. A historical representation is valid only with an explicit historical
mode; stale revision claims, fabricated selectors, inaccessible scopes, and
cross-realm or cross-timeline requests have distinct fail-closed codes.

The same pass adds append-only `hapa.assertion-reconciliation.v1` records.
Claim, belief, hypothesis, unknown, and bounded absence remain distinct;
beliefs bind a holder and knowledge cutoff, absence requires a non-universal
bounded search statement, and conflict/supersession are explicit relations.
The authority projection permanently denies accepted-canon, accepted-manuscript,
and external-publication mutation. Real-source verification and exact counts
are recorded in `docs/MEMORY_EVIDENCE_RECONCILIATION_2026-09-19.md`.
