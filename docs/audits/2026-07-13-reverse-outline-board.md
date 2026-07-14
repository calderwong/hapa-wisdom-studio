# Hapa Design Audit — Reverse Outline Board (2026-07-13)

Auditor: Codex · Standard: `HAPA_DESIGN_SYSTEM.md` v1.3 and
`DESIGN_AUDIT_CHECKLIST.md` v1.2

## Scope

Surface: source-synchronized Reverse Outline Board inside the Storyboard view.

Entry files:

- `web/index.html`
- `web/app.js`
- `web/styles.css`
- shared truth spine: `hapa_wisdom_studio/reverse_outline.py`,
  `hapa_wisdom_studio/server.py`, and `hapa_wisdom_studio/cli.py`

Audit method: static markup/CSS/JavaScript inspection plus focused UI,
accessibility, API/CLI, lineage, and non-mutation tests. No live project or
private manuscript was used.

## Scorecard

| Surface | A Tokens & Identity | B Cards & Components | C Motion | D Operator Functionality | E Protocol Gates | Total | Grade |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Reverse Outline Board | 2 | 2 | 2 | 2 | 2 | 10/10 | A |

## Findings

### A. Tokens & Identity — 2/2

- [PASS] The canonical deep-background, glass-line, ink/muted, cyan, gold,
  rose, and violet Neoblade tokens are mapped in the app root and scoped into
  the board instead of introducing untracked colors. Evidence:
  `web/styles.css:1`, `web/styles.css:242`.
- [PASS] The surface uses a deep neutral operator console, luminous hairlines,
  a notched panel, system cyan, resource/proposal gold, and narrative/lore rose.
  Micro-labels are uppercase monospace with tracking. Evidence:
  `web/styles.css:242`, `web/styles.css:248`, `web/styles.css:260`,
  `web/styles.css:266`.

### B. Cards & Components — 2/2

- [PASS] Source Scenes/Beats, planning-only artifacts, and reorder plans render
  as `hapa-card` records with explicit card type, granularity, and state data.
  Source-order/staged/selected status is also visible text, so hue is not the
  only channel. Evidence: `web/app.js:1383`, `web/app.js:1390`,
  `web/app.js:1478`, `web/app.js:1489`.
- [PASS] The resident detail inspector exposes exact manuscript, hierarchy,
  unit/offset/content, and artifact provenance; all five analytical fields stay
  visible on each source card. Evidence: `web/app.js:1297`,
  `web/app.js:1338`, `web/app.js:1450`.
- [PASS] The surface contains no art window or baked-in text image. All labels
  and statuses are live text. Evidence: `web/index.html:150`.

### C. Motion — 2/2

- [PASS] Hover/selection/dragging use an 180ms no-layout-shift transition;
  dragging has a bounded scale/tilt and dashed/text-redundant state. Evidence:
  `web/styles.css:259`, `web/styles.css:261`, `web/styles.css:264`.
- [PASS] Reduced-motion disables animation, transition, and smooth scrolling;
  the selection reveal helper also chooses non-smooth behavior under the user
  preference. Evidence: `web/styles.css:221`, `web/app.js:6`, `web/app.js:21`.
- [PASS] The board introduces no infinite video-context animation.

### D. Operator Functionality — 2/2

- [PASS] The first Storyboard work surface is an actionable reverse-outline
  console with scale/container selection, refresh, reorder, local undo/cancel,
  proposal creation, source detail, and plan replay—not a marketing surface.
  Evidence: `web/index.html:150`, `web/index.html:157`,
  `web/index.html:164`, `web/index.html:169`.
- [PASS] Selection updates a resident source/lineage detail rail. On stacked
  layouts, selection explicitly reveals and focuses that detail. Evidence:
  `web/styles.css:256`, `web/styles.css:277`, `web/app.js:1449`,
  `web/app.js:1457`.
- [PASS] Controls are at least 38px; icon buttons have accessible labels; drag
  has `Alt+Arrow` and named-button equivalents; local undo/cancel are explicit.
  Evidence: `web/styles.css:252`, `web/app.js:1391`,
  `web/app.js:1396`, `web/index.html:160`.
- [PASS] Loading uses `aria-busy` plus visible status copy; empty/error states
  carry symbols, recovery copy, and a visible refresh action. Evidence:
  `web/app.js:1498`, `web/index.html:153`, `web/index.html:160`.
- [PASS] Long board/detail/field regions have thin neon scrollbars; collection
  and plan counts remain visible. Evidence: `web/styles.css:304`,
  `web/index.html:153`, `web/index.html:176`.
- [N/A] The surface has no sound.

### E. Protocol Gates — 2/2

- [PASS] The truth boundary is visible before the controls: reorder is an inert
  branch plan, never prose movement. Persisted responses are rejected by the UI
  unless proposal-only and manuscript/head/canon mutation flags are false.
  Evidence: `web/index.html:155`, `web/app.js:1305`, `web/app.js:1515`.
- [PASS] An in-surface Contract & lineage reference explains the five fields,
  exact source bindings, Unknown handling, and registered machine schemas.
  Per-card provenance is reachable in the resident inspector. Evidence:
  `web/index.html:156`, `web/app.js:1450`.
- [PASS] UI, API, and CLI use the same core projection/plan/event/replay store.
  Evidence: `hapa_wisdom_studio/server.py:2308`,
  `hapa_wisdom_studio/server.py:3026`, `hapa_wisdom_studio/cli.py:815`,
  `hapa_wisdom_studio/cli.py:1876`.
- [PASS] The plan/event origin records are immutable, keep both orders, bind the
  exact source and hierarchy correction tail, and replay their digest chain.
  Evidence: `hapa_wisdom_studio/reverse_outline.py:260`,
  `hapa_wisdom_studio/reverse_outline.py:631`,
  `hapa_wisdom_studio/reverse_outline.py:843`,
  `hapa_wisdom_studio/reverse_outline.py:1011`.

## Facelift recommendations

No blocking facelift findings remain in this scoped surface. A future
cross-application design pass may replace the surrounding legacy Storyboard
controls with direct imports from the shared component CSS, but the reverse
outline already mirrors the canonical card/panel/control grammar and preserves
the app's existing IDs and behavior.

## Verification evidence

- `python3 -m unittest tests.test_reverse_outline tests.test_reverse_outline_surfaces tests.test_reverse_outline_ui -v`
- `python3 -m unittest tests.test_web_accessibility -v`
- `node --check web/app.js`
- `python3 -m json.tool hapa-node.json`
- `python3 -m json.tool schemas/reverse-outline-*.schema.json`

## Coordination note

The existing `wis-052-reverse-outline-board` work item is the authoritative
implementation card for this pass. Per the scoped handoff constraint, this
audit did not mutate a live application/Design Guild board, move a ticket, or
append to a live event database. This immutable report is ready to attach to
that card during the parent board-drain workflow.
