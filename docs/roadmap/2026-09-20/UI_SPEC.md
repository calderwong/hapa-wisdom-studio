# Wisdom Studio interaction specification
Version 1 · 2026-09-20 · design decision, not implemented-production claim

## Product promise
At every moment the user can answer: Where am I? What text/version is in scope?
What is happening? What changed? What can I safely do next?

Optimize for sustained reading and decision making. Use the Hapa Neoblade token
semantics, restrained accent edges, generous prose spacing and quiet surfaces.
Do not put instructions, aggregate telemetry or decorative heroes ahead of work.

## Navigation: five primary workspaces
| Workspace | User's question | Existing surfaces consolidated |
| --- | --- | --- |
| Write | What am I working on, and what is my next action? | Studio project/resume/import + Manuscript; selected-scene outline |
| Story | What does the story currently establish? | Story World + Storyboard + Distill (as a contextual action) |
| Cards | Which technique should I try? | Wisdom Cards; learning paths and taxonomy as optional filters/help |
| Review | What would change if I accept this? | Changes + blind comparison; pending decisions and rejected/deferred history |
| Learn | What has worked, and how strong is the evidence? | Card Lab + Experience + Inheritance Lab; separate subtabs for experiments, evidence, memory |
| Settings (utility) | What runs this, and who has authority? | Providers/models, Mode Studio configuration, identity, privacy, export/recovery |

Run/activity status is a global utility, not a sixth workspace. A deep link to a
prior workspace lands in the mapped screen and announces the new location.
Keep existing route and element identifiers via adapters during migration;
do not break old bookmarks, API/CLI actions or stored selection.

A fresh project opens a compact import/choose-source state. An existing project
resumes its last selected scene. No giant welcome hero. A single "Next useful
action" card is contextual: choose source, select scene, analyze, review, or
resume a failed run. Counts never imply quality.

## Shell and context contract (UX-001)
Desktop, >=1200 CSS px: 176px navigation; fluid work area; optional 320–360px
inspector. Header 60px; context bar ~48px. Workspace fills remaining viewport;
collection, manuscript and inspector scroll independently. Use min-height:0
and min-width:0 in all grid children. No page-long library preamble.
900–1199: compact labeled navigation, optional inspector overlay.
<900: five labeled navigation actions in a wrap/scroll band, one primary work
surface. Selection opens a dialog/sheet; Escape/Close returns focus to trigger.
At 200% zoom use the same responsive rules. Never hide labels behind numbers.

Always-visible context: project → document → scene, branch, source version and
save state. Source text, working draft and accepted head have distinct labels.
Changing project/branch with unsaved edits asks Save draft / Discard / Stay.
Changing selected scene cancels only the view subscription, not the actual job.
Keep selections/history per project; validate saved IDs after restore.

Use one visually primary action in each working region. Destructive/authority
actions include consequence and destination in their label or confirmation.
"Accept 1 change into Main v13" beats "Submit". Ordinary navigation never commits.

## Shared inspector contract (UX-002)
Record list and inspector share selected record ID, scope and version. Selecting
a row updates its visible selected state AND the inspector title immediately;
async detail shows skeleton with that title while fetching. Ignore out-of-order
responses by request generation/id. On selection, reset inspector scroll.
Desktop inspector stays resident. On narrow layouts open the detail sheet and
focus its title; Escape returns to the exact record. Long lists use paginated
or windowed loading with focus-safe fallback; count is "shown / matching / total".

Detail order:
1. Name, record type, selected scope, state and one-sentence practical meaning.
2. What to do next (one main action).
3. Relevant content/evidence excerpt.
4. Why this appears: trigger, source anchor, source vs inference, limitations.
5. Collapsed technical receipt: owner, actor, provider/model, exact IDs, revision,
   input/output digest, timestamp, lineage and API/CLI links.

A "Source" link jumps to the exact passage in the same project/version and offers
Back to result. Deleted/unavailable anchors say why and preserve the receipt.
Source facts, model inferences, unreviewed proposals and accepted canon are
separate types. Confidence is labeled model confidence; it is not truth.
Original Deck/Subdeck/tag labels are immutable source data; curated learning
paths are explicitly presentation mappings.

Card detail shows practical question, trigger, guardrails, selected-set capacity
("1 of 3"), and evidence strength. Unmeasured usefulness reads "Not measured";
never substitute usage count, model agreement or a proxy judgment.

## Run/status contract (UX-003)
Header summary is deliberately small: "Local AI · ready", "1 run · needs attention",
or "Offline · writing available". Expanding it shows capability-specific readiness.
Never collapse provider reachability, schema compatibility, canary verification,
Avatar participation and literary quality into one green lamp.

| Recorded state | User-facing copy | Available next action / invariant |
| --- | --- | --- |
| unknown/stale | Readiness needs checking · last checked time | Verify capability; writing stays available |
| configured only | Model selected · not yet verified | Verify; no claimed execution |
| queued | Waiting for local inference · position if known | Cancel queued request; show owner/blocking run |
| running | Evaluating scene · 2 of 3 completed | Open run, request stop; percent only from known denominator |
| slow | Still running · last update 24s ago | Show elapsed/heartbeat; never invent ETA |
| partial | 2 results saved · 1 failed | Inspect successful outputs; retry failed unit only |
| cancel requested | Stop requested · waiting for confirmation | Preserve result status; do not say stopped yet |
| cancelled | Stopped · 2 results preserved | Inspect or resume with new attempt receipt |
| interrupted/restarted | Interrupted · checkpoint recovered | Resume exact scope; stale input requires new run |
| failed/offline | Local AI unavailable · draft is safe | Retry verification / open settings / continue writing |
| succeeded | Proposal ready · source unchanged | Review proposal; completed generation is not acceptance |
| stale version | Source changed since this proposal | Compare versions/re-run; acceptance disabled with explanation |
| accepted | 1 change accepted into Main v13 | View version / rollback as new event |
| no evidence | No measured result yet | Explain required evidence and start a bounded test |

Job detail: user intent, stage, count, elapsed/last heartbeat, precise affected
scene/version, active Cards, role→actor→provider→model bindings, recorded budget,
successful/failed unit list, warnings and recovery action. Collapsed technical
receipt holds IDs/digests. Polling/live stream loss says "Connection lost; last
known running", not failed. Refresh resumes view from persisted run ID.
Any action exceeding one second changes visibly immediately. aria-live announces
stage transitions only, not every token. Errors remain inline until resolved;
toasts supplement persistent states.

## The guided writing loop (UX-004)
1. Select text/scene. Highlight exact bounded scope and show source version.
2. Choose purpose and one Card (NAR-007 as starter); optional set up to three.
3. Preflight shows what is sent, what remains private/local, provider/capability,
   token and time ceilings, intended output and authority. Advanced settings
   collapsed. If unavailable explain the specific missing capability.
4. Start creates a persisted run/idempotency key, shows job status immediately.
   Double-click cannot duplicate. Leaving screen keeps visible global status.
5. Results lead into Review with baseline and proposed variant linked to the
   same source digest. Nothing automatically replaces prose.
6. Decide at hunk granularity. Record acceptance/rejection/defer with actor.
7. Show destination version, save confirmation and reversible receipt.
   Rollback creates a compensating/new version, preserving previous history.

## Focused review (wis-143)
Two-column baseline/proposal on wide screens; stacked or unified diff on narrow.
Original text remains readable (serif option, 60–75 characters, 18px/1.65).
Persistent header: proposed branch, baseline version, changed-hunk count,
decision status. Diff uses +/− labels, text highlights, and screen-reader
annotations in addition to hue.
Each hunk: changed prose first; short reason; affected entities/canon and safety
findings on demand; Accept / Reject / Defer. Group final commit uses exact
selected hunks; deselected hunks never leak into accepted text.
"Edit proposal" produces a new variant identity. Unsaved edits visibly marked.
Conflict/stale source blocks acceptance with visible explanation; never silently
rebases. Reject preserves evidence; Undo produces an attributable event.
Blind comparison hides model/treatment labels until sealed judgment; allows tie,
abstain, rationale and "cannot judge". Operational proxy and genuine human
literary judgments are separate input types and cannot be relabeled.

## Story projections (wis-050…059,141)
Start with searchable, source-linked lists/tables. Graph, heatmap and timeline
are alternate views of the same records, never the sole way to find an item.
Characters: desire / knowledge / relationships / change with cited scenes.
Causality: because → choice → consequence, plus missing/uncertain edge.
Chronology: story time versus manuscript order visibly separate.
Promises: introduced / advanced / fulfilled / unresolved with source anchors.
POV: narrator vs focalizer vs knows/believes/unknown; distinguish missing data.
Heatmap: legend, measured vs inferred, per-cell explanation and table alternative.
Storyboard keyboard move/split/merge with proposal preview and undo; drag optional.
All views reuse the inspector/context contract. Filter chips are removable and
counts remain visible. A graph selection cross-highlights source and evidence.

### Causality plot, arc, and braid views (wis-053)

Evidence Class: sealed candidate causal analysis. Plot chain, Character arcs,
Subplot braid, and Records are alternate projections of one validated body-free
graph revision. Solid causal, double qualified, amber weak/unsupported, and
dashed `SEQUENCE ONLY` edges also carry text labels; hue is never the only cue.
Character lanes require exact Character Story Object bindings. Braid lanes show
exact shared Story Object references and never infer subplot identity.

Loading disables controls; success restores them; unavailable state keeps retry
and graph-head refresh without inventing a fallback. Search and deterministic
one-hop focus preserve shown/matching/total counts. Initial rendering is bounded
to 32 stable objects with focus-safe incremental reveal. Selection exposes exact
source spans, sealed anchors, and exact linked Storyboard/Scene Card/Beat records.
Source open revalidates version, hierarchy, offsets, and digest before navigation.
Replay verifies the stored revision chain; stale bindings fail closed. All views
remain candidate-only, read-only, narrow-screen usable, and keyboard operable.

### Timeline workspace (wis-054)

Evidence Class: sealed temporal-analysis candidate. The primary event table keeps
story chronology, manuscript/discourse presentations, duration, frequency,
Character/World Story Object bindings, and explicit relations in separate
columns. Search plus chronology, presentation, and history-overlay filters keep
shown/matching/total counts visible. Initial rendering is bounded to 50 events.

The optional dual timeline uses two explicitly titled axes; a flashback or recap
never rewrites story order. Character and world overlays require exact project
Story Object IDs, while absent joins say `Explicitly unbound`. Selection is
keyboard operable and synchronized across table, chronology lane, discourse lane,
and inspector. Exact source open revalidates project/version/hierarchy/unit
digests before navigating.

Conflict tickets expose severity, current status, affected stable IDs,
observation codes, exact source bindings, append-only reviews, and review-only
authority. No UI action auto-resolves or impersonates human literary judgment.
Loading, unavailable/no-fallback, no-match, unbound, stale-source, retry, success,
and replay states remain explicit. Replay requires the visible head digest,
determinism, zero ledger writes, and no canon or accepted-head mutation. The
surface remains usable at narrow viewport sizes and documents its full evidence
and recovery contract in `docs/TIMELINE_WORKSPACE.md`.

### Promise and M.I.C.E. thread ledger (wis-055)

Evidence Class: exact source-text spans supporting a human-confirmed
interpretation or provider hypothesis in an immutable narrative-thread record.
Source evidence does not itself prove that a promise exists, succeeds, or fails.
Open and progress are labeled as recorded unresolved states; a missing row is
“no evidence,” never an inferred resolution. Payoff remains terminal while
fulfilled, partial, false-promise, and uncertain assessments remain distinct.

The primary table keeps status, identity/statement, hybrid type and parent link,
current scene, evidence count, and alert links visible. Search and type/state
filters preserve matching/recorded counts. The alternate braid uses only exact
parent IDs and shared scene/evidence identities. Parent/child navigation and the
open → progress → payoff history expose the current residual, predecessor, and
successor for every state; no layout invents a missing transition.

Dormant, false-promise, and scale-mismatch tickets link exact thread, scene,
record, and evidence digests and state that they are deterministic metadata
conclusions rather than literary verdicts. Evidence buttons re-fetch and
revalidate project, manuscript version/digest, chunk/digest, offsets, quote, and
hierarchy before opening source. Loading, empty, no-match, unavailable/no-
fallback, stale-source, selected, retry, replay-pending/pass/failure states are
explicit. Replay must preserve the visible projection digest and record count,
proving no ledger write while confirming source bindings, closure order, and
no canon or accepted-head mutation. Controls are keyboard operable, targets are
at least 44px, content scrollers are contained, and the narrow layout stacks.

### POV, knowledge, and uncertainty matrix (wis-056)

Evidence Class: attributed narrative-epistemic state bound to an exact sealed
claim, perspective identity, temporal point, source binding, and provenance.
Narrator, focalizer, character, and reader are four distinct columns. A blank
cell says `No recorded state`; it never means unaware, false, forgotten, or
omniscient. Character cutoff follows story order; narrative access follows
discourse order.

The primary table renders bounded claim rows with explicit knowledge, belief,
memory, secret, and human-attested deception states. Claim search and state/
ticket filters preserve matching/recorded counts, and initial rendering is
limited to 50 rows. Selection exposes exact access IDs, perspective and identity
bindings, effective temporal point, assertion status, confidence, source IDs,
provenance, and digests. Source open revalidates temporal model, manuscript,
hierarchy, unit, and binding digests before navigation; no approximate jump is
allowed.

A narrator-knows/focalizer-unavailable pairing is labeled a structural POV
access-gap candidate, not a literary defect. The reader/focalizer comparison
preserves `literaryEffectAsserted: false`, `empathyInferred: false`, and
`lieDetectionPerformed: false`. Explicit `withholds` state is visibly protected
and never converted into an error. Deception appears only with explicit human
attestation, never model detection. Deterministic conflict tickets expose exact
affected IDs and append-only review lineage but cannot be auto-resolved here.

Loading, empty, no-match, unavailable/no-fallback, stale binding, selected,
filtered, retry, replay-pending/pass/failure states remain explicit. Replay must
preserve the exact visible head digest, prove deterministic zero-write custody,
and perform no canon or accepted-head mutation. All controls are keyboard
operable with 44px targets. At narrow widths the heading, filters, summaries,
detail, attention cards, and tickets stack; only the wide semantic matrix gets a
contained horizontal scroller.

## Settings: portable project custody (wis-117)

Evidence Class: fixture and live operational integrity evidence. Export success
does not measure literary quality. Settings presents private/restorable and
public/metadata-only as two explicit custody choices before download. The
private choice warns that bodies, artifact bytes, and absolute source paths are
included; public explicitly lists the redactions and cannot be restored.

A verified preview shows bounded component counts, manifest digest, archive
size, restore capability, and no-authority status. Changing project or scope
invalidates preview and disables download. Loading remains a stable explanatory
state; failure names retry scope without claiming a false empty export; success
names the downloaded scope and SHA-256 verification. Restore is intentionally
absent from the live browser: offline CLI accepts only a fresh destination and
cannot merge, move accepted head, promote canon, or claim literary quality.
Controls are native, status is polite, and the scope/count/boundary grids stack
without document overflow at narrow widths.

## Learn: experimentation without statistical theater
First screen: recent experiment + "Try a bounded comparison". Setup, run,
compare, decide, receipt is one flow (UX-006); no conditional-Elo prerequisite.
Explain control/variant in plain language. Show exact changed Card versions and
which variables were held constant. No-Card comparison always available.
Evidence kinds are visible: fixture, live model run, operational proxy, genuine
human, remote acknowledgement. Missing evidence is missing, not zero.
Utility views later show condition, n, uncertainty, held-out status, disagreement,
missing coverage and resets. Do not rank incompatible corpora/models/styles as
one universal score. "Uncalibrated" remains visible until WFL-013 evidence exists.
Continuous campaigns are off by default and follow held-out validation. Display
remaining budget, pause/stop and continuation policy before start.
Memory lives under Learn → Evidence/Memory, with recorded source versus inferred
recollection distinguished and exact source inspection one click away.

## Visual and accessibility system (UX-005)
Map canonical Hapa tokens; font Inter/system UI, mono only small metadata.
Keep body at least 14px, prose18px; muted text must still pass contrast checks.
No baked-in text or excessive uppercase prose. 8px spacing rhythm; panels12px.
Use hue for type and explicit text/icon for state. Accent/glow only on selection,
active work or genuinely important warnings. Avoid competing luminous panels.
All interactive targets >=44px; focus ring3px with offset, never clipped by
notched containers. No color-only differences. Visible disabled-action reason.
Native buttons, labels, headings, landmarks and dialog semantics; skip to work.
Search "/" only outside inputs/editors; Escape closes layer; no editor hijacking.
Hover180ms with no layout shifts; scene change may fade400ms; no default idle
animation around prose. Reduced-motion removes nonessential movement.
Dialogs trap focus natively; close restores focus. Status announcements polite,
critical failed commit assertive; no repeated live announcements of long results.
Large content scrolls independently with visible scrollbar and scroll-region
labels. Respect browser zoom, text scaling and contrast preferences.

## State pattern library
- First use: explain one next action and what will be stored; import/choose sample.
- Empty collection: what it is, why empty, primary create/import action.
- No matches: keep query and filters visible, clear filters, show total count.
- Loading: stable skeleton and selected title, never flash a false empty state.
- Permission denied: owner/required role and request/access route; no silent hide.
- Unsupported: name missing adapter/contract and available alternatives.
- Partial: show completed items AND failed count/retry scope.
- Offline: cached data timestamp/read-only status; keep writing if local storage
  works; distinguish storage failure from provider failure.
- Unsaved: persistent draft indicator; navigation interception only when needed.
- Conflict: show both versions, preserve draft, require explicit new decision.
- Success: specific consequence + receipt + undo route; no generic "Done!" alone.

## Migration and verification
Add the shell and shared components incrementally behind a local feature toggle.
Preserve old deep links and focus IDs until parity fixtures and bookmarks pass.
Move existing panels into contextual drawers/subtabs; avoid rebuilding stores.
Freeze current accepted-head/provider authority tests as regression guardrails.
Production completion requires browser evidence on actual API data, not only
static string/snapshot assertions. Test tables include success, slow, partial,
offline, stale inputs and permissions. Prototype uses synthetic records only
and demonstrates representative states; it does not prove production parity.

## Acceptance walkthroughs (record elapsed, errors, help requests)
Targets are product goals, not claimed test results:
1. First visit: identify project, source version, local runtime and next action
   in <=10s; resume a scene in <=2 actions.
2. At 1440x900 and deep list scroll, select the last Card; selected record and
   updated detail visible together with no document hunt. Repeat by keyboard.
3. At 390x844 and 200% zoom, select record → visible sheet → Escape returns focus;
   no horizontal document overflow. No number-only navigation.
4. Find NAR-007, read guardrail, choose it and return to selected text with scope
   intact in <=4 deliberate actions.
5. Start, navigate away, reopen run, simulate one failed unit; determine saved
   work and retry scope without opening technical JSON.
6. Request stop; show pending state until acknowledgement. Reload mid-run;
   same run/attempt and checkpoint visible, no duplicate inference.
7. Review two hunks, accept only one, verify exact new head; reject other,
   restore via new event. Repeat stale-baseline and keyboard-only paths.
8. Compare blind variants, choose tie/abstain, reveal only after sealed judgment;
   verify no proxy-to-human relabeling.
9. Provider offline: write/browse still works if storage available. Storage
   unavailable: unsaved data retained and acceptance blocked truthfully.
10. Ask the user to explain "proposal", "accepted", "verified capability" and
    "unmeasured quality". Log confusion as a defect. Automated proxy walkthrough
    can unblock engineering; genuine usability/literary feedback remains separate.
