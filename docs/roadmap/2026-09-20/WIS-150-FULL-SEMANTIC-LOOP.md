# WIS-150 — full semantic Writers Studio loop gate

Status: scoped release gate passed  
Implementation revision: `dff06f32ec50655ca9e4a32b9cd824cce889ea27`  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC

## Result

The usable single-provider Writers Studio slice is verified on the current
source revision. A fresh production oMLX probe reached
`qwen38-flash-next`, revision
`2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8`, through adapter `1.8.0` and
passed the independent Card/routing, semantic-distillation, Card-answer,
Storyboard, and bounded-Writer contracts. The probe took 142.039 seconds and
expires at `2026-09-21T08:12:38.966874Z`.

The complete current regression passed **1,210 tests in 284.740 seconds**.
A focused rerun of the seven representative API/CLI lineage tests named in the
receipt passed **7 tests in 7.284 seconds**. A fresh deterministic smoke on the
same revision imported and validated all
160 Cards, ingested a synthetic manuscript, produced all 160 deterministic
Card answers, created a three-Card evaluation and inert revision transaction,
and recorded 175 append-only events in 0.662331 seconds.

This gate does not relabel one provider/model as independent Avatars and does
not manufacture human literary judgment. Production Registry/Hermes Avatar
binding remains explicitly owned by `WFL-002`; a repeated real Hermes
experiment is `WFL-008`; genuine human blind ballots remain `WFL-012`.

## Workflow acceptance matrix

| Stage | Result and evidence class | Exact evidence |
| --- | --- | --- |
| Import | Passed on current source with a synthetic public fixture. | Smoke `smoke-d21f9c9e632fde28`; manuscript `msv-00f49d94d1774180`; 160-Card source digest `ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08`. |
| Semantic distill | Live provider contract passed; durable candidate/review lineage passed in fixtures. | Probe `provider-probe-371151ff243b4579`; distillation verification `24ffc0c7809c7b658dd46208895a9e58d86dc8807d69272ab226a450854d254b`; `SemanticDistillationSurfaceTests.test_api_and_cli_share_candidate_review_replay_and_recovery`. |
| Review | Passed with append-only candidate decisions and stale-head refusal. | The same API/CLI surface test plus `SemanticReviewSurfaceTests.test_api_and_cli_append_the_same_projection_lineage`. |
| Card reasoning / Council | Live single-provider Card/routing contract passed. Council construction, partial/failure recovery, retry and common Activity integration passed in fixtures. | Probe Card digest `f5854fe08174ce640eb12bc79bb39aa1fda7fa00dc908b83235c65bfca8ab272`; WIS-138 and WIS-148 receipts. Live multi-Avatar participation is not claimed and is linked to `WFL-002`. |
| Storyboard | Live provider contract passed; proposal materialization and editable workbench passed in fixtures. | Storyboard verification `8554887d409b9664a003a971e0155ccee1a034889b4e0e2e1bb2f755b96a4f11`; `CardGuidedStoryboardGeneratorTests.test_golden_storyboard_has_meaningful_beats_and_exact_provider_card_source_provenance`; WIS-141 receipt. |
| Bounded rewrite | Live provider contract passed; exact span, guard, branch and recovery contracts passed in fixtures. | Writer verification `470024a07ef96246e7a71ced23dd1871e28c9ad4119ebd45bf8e40b5ddb1aca0`; `WriterGenerationTests.test_verified_generation_creates_distinct_inert_branches_and_replays`. |
| Sentinel | Passed with exact Writer/Preview/Card/base bindings and hard-gate enforcement. | `ContinuitySentinelTests.test_template_binds_exact_writer_preview_transaction_cards_and_base`; `RevisionAcceptanceGateTests.test_sentinel_continuity_and_constitution_failures_are_hard_gates`. |
| Blind evaluation | Passed as a sealed, delayed-unblinding fixture/proxy mechanism with tie and abstention. Genuine human literary evidence remains unmeasured. | Blind-evaluation backend/API/CLI/UI tests; UX-005 walkthrough 8; MWP-035 proxy closeout. |
| Decision | Operational release decision passed under Calder-authorized proxy authority. Exact acceptance/rejection/partial/rollback mechanics passed only in disposable fixtures; no live accepted head or canon was changed. | MWP-044 decision-path report; WIS-143 receipt; proxy boundary in this receipt. |
| Card Experience | Passed as append-only, idempotent, replayable and recoverable. | `WisdomStudioCoreTests.test_card_council_creates_transaction_and_experience`; `ExperienceStoreTests.test_projection_replay_and_recovery_never_change_ledger`. |

## Lineage and interface parity

The workflow is not represented as one authority-widening transaction. Each
domain keeps its own immutable aggregate while binding the exact project,
manuscript/source revision, semantic candidate, Card revision/run, Storyboard,
Writer variant, Sentinel assessment, blind session, decision and Experience
references it is allowed to know. This is deliberate: a model proposal cannot
silently become an accepted manuscript or canon fact.

The full regression verifies matching backend projections across the
authenticated UI/API/CLI surfaces, including semantic review, Storyboard,
Writer generation, Sentinel, rewrite review, blind evaluation, Experience,
replay and recovery. Representative exact parity tests are named in the
machine-readable receipt. UI_SPEC state, provenance, evidence, recovery,
keyboard and responsive requirements remain covered by UX-003, UX-004, UX-005,
WIS-141, WIS-143 and WIS-148.

## Quality, scale, security and performance

- Novel-scale incremental recomputation is covered by the 150,000-word
  single-scene-change test and the completed WIS-123 benchmark gate.
- Semantic and Card quality harnesses reject fabricated anchors, empty-output
  gaming, duplicate stuffing, unsupported claims, identity churn and threshold
  drift. Those are machine-labeled engineering gates, not literary scores.
- MWP-070 passed 119 focused security/privacy tests and the current full suite
  passed the untrusted-content, web-security, ownership, auth, replay and
  tamper-resistance gates. MWP-073 additionally recorded zero gitleaks findings.
- MWP-052 records a seven-stage valid-artifact rate of 1.0, 54.734605 seconds
  of RGB provider wall time, 231,686,144 bytes maximum observed RSS, and
  65,432,379 bytes maximum peak Python allocation. It makes no p95, joule or
  endurance-scale claim.
- Provider reachability, contract compatibility, current capability
  verification, Avatar participation, proposal authority, accepted-head
  authority and literary quality remain separately labeled. No placeholder
  capability is presented as live or measured.

## Recovery and authority boundary

Replay, restart recovery, idempotent retry, stale-head refusal, online backup,
fresh restore and tamper detection all passed their current tests and inherited
release drills. No command in this gate changed the live evaluation database,
accepted manuscript head, Card source, canon, Registry, Hermes profile or
external system.

The current-source live provider proof establishes one qualified local model
route, not Avatar independence. Calder's authorization permits Codex to close
the operational engineering gate as
`codex:operational-review-proxy`. It does not constitute a genuine human
literary preference, canon judgment, voice-preservation finding or quality
improvement claim.

Machine-readable receipt: `wis150-full-semantic-loop-verification.json`.
