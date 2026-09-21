# Hapa Design Audit — Wisdom Studio (2026-09-20)
Auditor: Codex · Standard: HAPA_DESIGN_SYSTEM.md v1.3, NeonBlade Operator
Scope: live :8812 Cards/navigation and source review of shared shell/status.
Source: web/index.html, web/styles.css, web/app.js at b0c22ed.
This is a focused audit, not a full WCAG or literary usability certification.

## Scorecard
| Surface | A tokens/identity | B components | C motion | D operator function | E truth/provenance | Total | Grade |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Cards + shared shell | 1 | 1 | 1 | 0 | 2 | 5/10 | C |

A: Hapa variables exist, but most rendered styles use a second parallel palette.
B: source detail is strong; the working collection and detail hierarchy need work.
C: reduced-motion support exists; hover translates cards and current work does
not consistently enter a visible detail-fetch state.
D: library content starts multiple screens down; twelve peer destinations and
number-only medium-width navigation obscure tasks.
E: provider, source/curated labels and M6 evidence boundaries are explicit.
The plan preserves that rigor while reducing first-screen explanatory density.

## Measured live observation
At a 1417×1152 viewport, Cards view begins at y=162; card-grid and card-dossier
begin at y=4524.83. Grid height=27103.19; full view height=31526.02.
Screenshot inspected through the in-app browser: first screen shows readiness,
title and learning-path exposition, no actual Card collection.
Coordinates reflect this observed runtime and data, not a universal page height.

## Findings filed to Design Guild
1. **DG-WIS-20260920-01 · P1 · Task hierarchy and first-screen utility**
   Evidence: web/index.html:40 (twelve peer destinations), :280–327 (library
   preamble), web/styles.css:211 (font-size:0 navigation at medium width).
   Action: UX-001 task-first five-workspace shell, contextual learning filters,
   persistent source/version scope; readable navigation at all sizes.
2. **DG-WIS-20260920-02 · P1 · Selection-to-detail visibility**
   Evidence: web/styles.css:188 (document-relative sticky inspector);
   :211 (inspector stacked after collection); web/app.js:3126 (pointer selection
   without focus/reveal), :3184 (keyboard-only detail focus).
   Action: UX-002 viewport-contained inspector and narrow sheet/focus restore.
   Validate deepest list item with source and detail in the same desktop frame.
3. **DG-WIS-20260920-03 · P1 · Detail fetching and distributed operational state**
   Evidence: web/app.js:3168–3187 awaits detail APIs, then replaces dossier;
   no matching detail loading/skeleton state in that function; catch reports toast.
   web/app.js:95+ defines the shared readiness banner while per-operation
   readiness is distributed across render functions.
   Action: UX-002 shows selection-bound loading; UX-003 unifies capability/run
   states, preserving exact backend semantics and persistent recovery guidance.
4. **DG-WIS-20260920-04 · P2 · Token/control consistency and readable density**
   Evidence: web/styles.css:2–29 duplicates Hapa/base accent tokens;
   :38 default button minimum32px; :188 Card hover translateY(-3px).
   Action: UX-001 maps canonical tokens; UX-005 tests >=44px targets, contrast,
   focus, text scaling, reduced motion and no hover movement. Avoid a decorative
   glow makeover that reduces prose readability.

Guild cards are cross-links for audit tracking; Studio UX cards own implementation.
They do not represent a second competing implementation backlog.

## Proposed pattern proof
docs/roadmap/2026-09-20/prototype/ is a synthetic, local-only demonstrator.
Its five primary routes, resident desktop Card detail, narrow dialog, review
decisions and operational-state selector are inspectable. No real provider or
manuscript is connected. It is not scored as a production fix. Browser validation
and limitations are recorded in the roadmap VERIFICATION.md.

## Re-audit gate
After UX-005, append a new dated audit against the actual running app and new
source revision. Re-score all five dimensions; keep this baseline immutable.
Operational proxy can close engineering proof. Actual user feedback remains
separate and must never be fabricated to improve the score.

