# Wisdom Studio: a usable development path
Date: 2026-09-20 · scope: remaining Studio board + interaction design
Status: implementation plan; the linked prototype is an inert design demonstrator.

## Decision
Ship a coherent writing/review loop first. Preserve existing stores, provenance,
authority checks and /v1 contracts. Make the workflow legible before adding more
parallel surfaces. The 42 MWP cards remain Done and unchanged; that engineering
milestone does not mean the Ultimate Writer's Studio or efficacy flywheel shipped.

The baseline has 185 cards: 120 Done and 65 open. Of the 143 non-MWP cards,
78 are Done. They are related roadmap work, not an unrelated discard pile.
Every one of the 65 open cards appears exactly once in board-plan.json and
CARD_MAP.md. Original titles, acceptance and dependencies are retained in
board-before.json and append-only event history.

## Work sequence
| Stage | Outcome / exit gate | Work |
| --- | --- | --- |
| 1. Usable core | One selected passage → bounded proposal → explicit decision → recoverable version, with understandable status | Source/runtime reconciliation; shell; evidence inspector; run states; focused review; recovery; UX walkthrough |
| 2. Story navigation | Source-linked story facts, clear proposed/accepted distinctions, keyboard editing and reversible export | Storyboard, characters, causality, chronology, promises, POV; author pilot |
| 3. Bounded experiment | One reproducible scene comparison, controls and blind judgment capture | Pin Hermes compatibility; reuse existing contexts/runs; critique; manual experiment runner |
| 4. Trustworthy measurement | Held-out validation before automation; uncertainty and replay visible | Calibration, contribution, conditional ratings, utility dashboard; then opt-in campaigns/policy |
| 5. Ecosystem integration | Real owner acknowledgements and portable contracts | Anvil, Overwind, Lore, Lance, Quest Keeper, Overcard, Janus; encryption |
| 6. Expansion | Advanced world visualization, collaboration and distinct writing profiles | Maps, federation, cultural review, agent profile deployment; broad release gate |

Stage order is a default queue; only actual prerequisite relationships are hard
dependencies. A missing media owner, Hermes, or Avatar Registry cannot prevent
local writing, browsing, deterministic inspection or the single-provider loop.
The complete multi-Avatar gate remains open until real bindings are available.

## Start here
1. OPS-001: choose and record the authoritative checkout/runtime/release lineage.
   The clean evaluation worktree is b0c22ed; Desktop checkout is d95c4e7.
   Do not merge, reset or overwrite either checkout implicitly.
2. UX-003 and wis-122 can be scoped alongside this read-only reconciliation:
   shared job status/recovery presentation and complete-project recovery proof.
3. UX-001 → UX-002 → wis-143 / wis-071 → UX-004 → UX-005.
   Finish this path before adding another top-level workbench.

Keep at most two implementation cards actively owned at once, plus one review.
Local inference concurrency defaults to one. Ready means prerequisites are Done;
priority does not waive dependencies. The board's Ready lane is deliberately
small. Old in-progress entries from July are requeued with their owners and
partial implementation evidence retained; this pass does not claim anyone is
currently executing those cards.

## Scope reconciliation
- wis-091: close against current verified local oMLX work, bounded context and
  endpoint-security tests, plus MWP-073 provider evidence. LLaDA remains an
  optional adapter; no old model is restored as the default.
- WFL-000: planning contract accepted through Calder's authorized operational
  proxy. It grants no new unattended run, spend, remote transfer or profile
  deployment. Synthetic/owned fixtures first; retain separate human evidence.
- wis-122: keep open. MWP-073 proves a memory-database restore; the old card asks
  for complete-project heads, rejected cases, source pointers and repair.
  Verify this exact surface instead of equating those two claims.
- wis-148: existing recovery implementation/tests are reusable. Remaining work
  is integration into the common status surface and runtime-bound evidence;
  no new recovery engine is called for.
- WFL-001/004/005/007/012: audit/adapt the existing run, context, variant and
  blind-review contracts first. New incompatible parallel stores need an ADR.
- WFL-018: advanced utility/ratings stay later. UX-006 supplies the early
  experiment setup/compare surface, so users can test before ratings exist.
- WFL-020 precedes continuous campaigns; WFL-017 and WFL-019 follow the validated
  pilot. WFL-025 can ship the local lab independently of WFL-024 profiles.
- Human review is an evidence class, not an engineering waiting room. Proxy
  decisions stay labeled proxy. A lack of real reader judgments means
  "uncalibrated"; it never becomes a fabricated quality score.

## Local experiment envelope (planning defaults, not execution)
One user-started experiment, one scene up to 2,000 words; explicit 1–3 active
Cards; no-Card, A, B and A+B arms when applicable; two repeats, at most eight
writer calls. Preflight must additionally count evaluator calls (maximum eight),
set a model-verified input-context ceiling and output ceiling (initial proposal:
16,384 input / 2,048 output tokens per call, bounded down by actual capability),
and cap wall time at 20 minutes. One GPU job, local-only, no automatic retries
beyond one failed unit, no silent fallback, no background continuation by default.
If a Card combination requires more than three active Cards, reject preflight
or define a separately qualified sequential-pass experiment. Never silently
truncate the set. Preserve all attempts and cancellation acknowledgements.
Budgets remain editable before start and are sealed into each run.
Safety/voice/causal-preservation dimensions are gates, never averaged away.

## Release boundaries
Usable-core release: UX-005 plus complete recovery proof and current operator
docs. Broader semantic/novel gates remain wis-150 / wis-127 / wis-128.
A planning prototype is not a production release. Live :8812 remains unchanged
by this pass. The published release receipts continue to describe their pinned
source commit, not these later planning documents.

## Delivery artifacts
- [UI specification](UI_SPEC.md): navigation, component contracts, states,
  accessibility, microcopy, migration and acceptance scripts.
- [Interactive prototype](prototype/index.html): synthetic sample, five spaces,
  search/detail, bounded run simulation, review and status failure examples.
- [Audit](../../audits/2026-09-20-wisdom-studio.md): observed evidence and findings.
- [Card map](CARD_MAP.md) / [machine plan](board-plan.json).
- publish-board.mjs: dry-run by default, scoped, append-only and idempotent.

