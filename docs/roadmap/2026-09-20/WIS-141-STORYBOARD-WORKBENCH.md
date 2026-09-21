# wis-141 — synchronized Storyboard and reverse-outline editing

Status: implemented and verified to live-clone operational evidence  
Implementation revision: `e0b1b65998065013c7c8636cb12efb92551e6456`  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC  
Quality truth: interaction and custody measured; literary quality not measured

## Acceptance mapping

1. **Drag, reorder, split, merge, and edit remain proposals — verified.** The
   reverse outline stages drag/button/Alt+Arrow movement locally and persists
   only an inert branch plan with append-only undo/cancel events. The durable
   workbench validates and checkpoints edit, split, and merge commands but
   materializes only `proposed` Story Artifact revisions/identities. Tests cover
   every operation, stale inputs, invalid membership, interruption, recovery,
   and append-only triggers.
2. **Selection synchronizes the workspaces — verified.** One selected exact
   Scene resolved the accepted manuscript/version/digest and Unicode span,
   current Story Artifact revision, three semantic candidates, and one sealed
   Card finding. Character, plot/causal, timeline, and world panels displayed
   explicit `Unknown` states because the artifact had no exact current Story
   Object links; no title or text-similarity guess was substituted.
3. **UI, API, and CLI proposal behavior has parity — verified.** The browser
   submitted through the authenticated workbench API and displayed the same
   aggregate/checkpoint record returned by CLI `show` and `replay`. The focused
   surface suite proves API/CLI equality for templates, command creation,
   list/show/replay/recover, reverse-outline projection, plans, events, and
   replay, including authentication, closed inputs, and project scoping.
4. **Keyboard, undo, and lineage — verified.** In browser, a local edit was
   staged and then removed with Command+Z from the workbench panel. A second
   staged edit created one completed durable command with three chained
   checkpoints and a valid replay. The existing reverse-outline plan retained
   its proposed and undo events without source application. Tests cover
   Control/Command+Z, Escape, Alt+Arrow movement, buttons, drag state,
   append-only lineage, and restart discovery.
5. **Scoped residual — complete.** Existing implementation was retained and
   reverified through the shared exact-selection inspector, keyboard controls,
   local undo/cancel, durable recovery, and source synchronization. No successor
   is required for this interaction contract; provider-backed Storyboard
   generation remains a separate already-tracked capability gate.
6. **UI states, provenance, and recovery — verified.** Loading, empty,
   exact-selection, explicit-unknown, staged, clean, completed, unavailable,
   error/retry, source-stale, recoverable, and replay-success states are
   implemented. The layout states its proposal-only boundary before the action,
   repeats exact IDs/digests in review/history, and keeps recovery distinct from
   manuscript undo.

## Exact operational receipt

`wis141-storyboard-workbench-verification.json` is SHA-256
`90711d5dbdfd8164e70604dda3c898f375683b367dc1eb8bd86be7749f63063a`.
The test used an isolated copy of the existing local Storyboard proof project;
its private project name and source body are omitted from the receipt.

The synchronized reverse-outline projection contained:

- one Scene card and seven Beat cards;
- one exact artifact-backed card;
- seven explicit-unknown source cards rather than invented analysis;
- four planning-only artifacts excluded from source-order mutation; and
- one historical two-move plan with two append-only events, currently undone.

## Browser-created durable proposal

- Command: `storywork-ui-muatzkt8-8025b7bd2455423b`
- Command digest:
  `8c605f12e6c801d6b5e38f6151bcc0acd87fa73aa0fc43dca899067a52dcd270`
- Materialization manifest:
  `370833976d8cc290bc50e1c64a6de99720b73b620753ae972627ce7f3214fcb3`
- Output revision: `storyrev-b9daf58f0c2e4a85`, revision 2, proposed
- Output revision digest:
  `e2fcbc574498ac974286128aaf4df7650ff5baaa22ef4ffa56ac6a1e8c5985b5`
- Checkpoints: submitted → step-materialized → completed
- CLI replay: deterministic, append-only chain valid, record digests valid,
  output valid, no failures, no accepted-head/manuscript/canon mutation

The operation added one Story Artifact revision, one workbench command, three
checkpoints, and four metadata lifecycle events. It added no manuscript
version, source document, hierarchy manifest, or Story Artifact identity. The
accepted head remained `msv-368aa572ddd14227` before and after.

## Browser evidence

The exact implementation ran from the isolated database at
`127.0.0.1:8828`, browser tab 21. The Storyboard view visibly showed:

- source-synchronized Scene/Beat counts and an artifact-backed Scene card;
- exact manuscript, hierarchy, unit, Unicode offset, and digest lineage;
- synchronized manuscript/artifact/semantic/Card panels with explicit Unknowns;
- the proposal-only edit/split/merge workbench and authority boundary;
- a local staged review removed by Command+Z;
- one durable completed proposal with one output and three checkpoints; and
- replay toast `Replay verified 1 proposed output · no accepted write`.

At 1265 pixels,
`body.scrollWidth == documentElement.clientWidth == 1265`; there was no
document-level horizontal overflow. The exact-build tab remains open for
operator review.

## Automated evidence

- `44` reverse-outline, workbench, registration, adversarial UI, API/CLI, and
  Card-answer/Storyboard surface tests passed in `8.191s`.
- Tests cover edit/split/merge proposal materialization; keyboard/drag/button
  movement; local and persisted undo/cancel; interruption/recovery; exact source
  binding; role and project authority; and responsive UI state contracts.
- The operational database passed `integrity_check=ok` with zero foreign-key
  findings. Its final SHA-256 is
  `8152866194bb1deb2538d86eb6626378417d5a23c1b5a7e8b366159e5f967d99`.
- Receipt JSON parsing, JavaScript exercised by UI tests, CLI replay, and
  `git diff --check` passed.

## Evidence and authority matrix

| Evidence class | Result |
| --- | --- |
| Core/API/CLI/UI implementation | Yes |
| Fixture and adversarial operations | Yes |
| Existing local proof project opened in exact build | Yes |
| Browser keyboard undo and durable proposal | Yes |
| Accepted manuscript/source/hierarchy mutation | None |
| Provider or Avatar invocation | None |
| Genuine human literary review | No |
| Literary or reader-effect quality | Not measured |
| Canon judgment or mutation | Not performed |

This closes the synchronized editing and recovery contract. It does not claim
that a proposed architecture change improves the story; that requires separate
human or blinded quality evidence after an explicit review decision.
