# Accessibility and browser QA

This Studio targets WCAG 2.2 AA keyboard, naming, status-announcement, motion, reflow, and contrast behavior. The automated checks protect the static contracts; they are not a WCAG certification and cannot replace assistive-technology testing in a running browser.

## Implemented contract

- A keyboard-visible skip link moves focus to the main workspace.
- The application exposes a named header, Studio-spaces navigation, main landmark, and one labelled view at a time. Inactive views use the native `hidden` state as well as their visual class.
- Every static form control has a programmatic label, and every static or generated button declares its button type.
- Navigation supports Tab plus arrow, Home, and End focus movement. Projects are native buttons. Wisdom Cards support Enter and Space. Card, Storyboard, Tag Registry, and causality interactions restore or hand off focus when dynamic content changes.
- Current navigation, project, Card, Story World projection, Storyboard artifact, and causality selections expose a selected/current state where appropriate.
- Routine progress uses polite status regions. Request failures also update a dedicated assertive announcer without moving focus.
- Reduced-motion preferences disable view, hover, and transition motion; scripted scrolling switches to non-smooth behavior.
- Focus rings include buttons, form controls, links, summaries, and programmatically focusable results.
- Secondary labels repaired in this pass exceed a 4.5:1 contrast ratio against the Studio background.
- At 720 CSS pixels and below, the Studio-spaces navigation follows DOM order as a labelled sticky strip. Required controls remain visible, targets are at least 44 pixels high where space is most constrained, and Avatar cards collapse to one column.
- Blind Review exposes labelled profile/session forms, four role-specific score
  groups, exact-quote evidence controls, and an explicit seal confirmation. Its
  standard participant selector is human-only and plainly announces why
  provider-model submission is unavailable.
- Production JavaScript has no debug-console calls or inline event handlers.

## Automated verification

Run the focused accessibility contract:

```sh
python3 -m unittest tests.test_web_accessibility -v
```

Run the neighbouring author-facing UI contracts:

```sh
python3 -m unittest tests.test_web_accessibility tests.test_author_ui tests.test_tag_registry_ui tests.test_blind_evaluation_surfaces -v
```

The focused suite checks valid JavaScript syntax, unique IDs, view/navigation relationships, static control names, explicit button types (including generated markup), keyboard/focus hooks, live regions, reduced motion, mobile navigation, repaired contrast colors, and console/inline-handler cleanliness.

## Post-deploy live-browser checklist

Complete this checklist after starting the reviewed build. Record browser, operating system, viewport, assistive technology, result, and any console message for every failure.

### 1. Clean load and landmarks

1. Open the Studio at a desktop viewport around 1280 × 800 with developer tools showing the Console.
2. Reload with the Console cleared. Confirm no error, warning, CSP violation, failed script, or unhandled-promise message appears.
3. Confirm the page title is `Hapa Wisdom Studio` and the visual order is header, Studio-spaces navigation, then the workspace.
4. In a screen-reader landmarks/rotor menu, confirm one banner/header, one navigation named `Studio spaces`, and one main region. Confirm only the visible view's heading/content is discoverable.

### 2. Keyboard-only primary author journey

Start with the mouse or trackpad untouched.

1. Reload, press Tab, and confirm `Skip to studio workspace` becomes visibly focused. Activate it and confirm focus lands at the workspace before the first view's content.
2. Tab to the Studio navigation. Use Right/Down, Left/Up, Home, and End; confirm focus moves predictably and wraps. Activate each view and confirm its heading receives visible focus while inactive views cannot be tabbed or read.
3. Return to Studio. Complete `Project name`, choose `Form`, and activate `Create studio` with Enter. Confirm the created project is selected and focus remains on its replacement project button after refresh.
4. Enter source name and writing, activate `Import writing`, then activate the relevant distillation action. Confirm progress is announced and keyboard focus is not lost.
5. Open Wisdom Cards, Tab to a Card, and activate it once with Enter and once with Space. Confirm the selected state changes and focus lands on the Card dossier.
6. Open Storyboard, create or select an artifact, then revise or change its decision state. Confirm keyboard selection moves focus to the detail panel and a re-render returns focus to that panel.
7. In Story World, choose a causality target with the keyboard. Confirm selection survives the render and focus returns to the equivalent target.
8. Tab through every visible control and expandable `summary`. Confirm there is no trap, no unexplained focus jump, and every focused element has a clearly visible three-pixel outline.
9. In Distill, choose an Incremental semantic distillation scale and activate `Preview incremental work`. Confirm the concise status is announced, focus moves to the result, and every unit detail is keyboard-expandable. Confirm the preview shows `Provider calls avoided`, `Provider calls required`, both percentages, and the radius-1 reason without performing a run.
10. Confirm `Run explicit incremental distillation` is disabled until a valid plan and current semantic provider verification exist. Activate it once, verify that it remains a separate deliberate action, and confirm focus returns to the completed result. Then keyboard-activate run-status, replay, and project-recovery checks; their messages must explicitly report no canon or accepted-head mutation.
11. In Card Reasoning Lab, move through Coverage view, Answer status,
    Activation bundle, Deck, Subdeck, and Canonical tag with the keyboard.
    Confirm Unknown and Coverage debt remain distinct, `Exploration priority`
    places conflicting/quarantined rows before exploratory rows, and clearing
    filters does not steal focus. Expand Provider provenance and confirm it says
    no Avatar participation. A quarantined row must announce counts/reason codes
    and must not contain rejected provider text.
12. Open Blind Review, create or revise a reader profile, and create a bounded
    session. Confirm the pre-seal session list and A/B packet expose only generic
    version/sample labels—never version IDs, branch names, change summaries,
    Card recommendations, Advocate preferences, results, or mapping. Complete
    all four reader-role forms with exact quotes, check the explicit seal
    confirmation, and seal. Confirm unblinding appears only afterward and that
    the result states `Evaluation is not acceptance` and accepted head
    unchanged. Replay the session and confirm focus remains in the workbench.

### 3. Status and error announcements

With VoiceOver on Safari (and NVDA or JAWS in a supported Windows browser when available):

1. Confirm the connection/readiness, manuscript metadata, Storyboard generation, semantic distillation, Card answer, Avatar Registry, and Experience updates are announced politely without interrupting reading.
2. Trigger one safe validation error, such as trying to import empty writing or running an action without a required selection. Confirm the error is announced once and focus stays at the initiating control.
3. Confirm current navigation and selected Project/Card/Story World states are spoken, and every search, filter, text field, select, and textarea has a useful name.
4. Confirm generated Cards and Storyboard artifacts expose their purpose and selected/current state rather than being announced as unlabelled containers.
5. Confirm the Incremental Distillation plan/run summary is introduced by its labelled panel and status, unit outcomes announce `Reuse sealed result` or `Recompute semantics`, and expanded reuse details announce provider invocation, semantic recomputation, exact-digest, prior-replay, and source-to-target lineage truth.
6. Confirm the Card coverage summary announces current, not-yet-evaluated,
   stale, filtered, and revision-set information once per filter change. The
   160-row result itself is not a live region. Confirm stale rows are spoken as
   stale/not current and every row repeats `not canon`, `accepted manuscript
   head unchanged`, and `Avatar not invoked` without implying an action occurred.
7. Confirm Blind Review announces profile/session creation, role submission,
   readiness to seal, sealing, and replay once each. Before seal, ensure no
   mapping or completed-result preference is spoken. Confirm the provider note
   says typed IDs cannot prove participation and that provider-model is not an
   Avatar identity.

### 4. Reflow, zoom, and touch-sized actions

1. At 1280 CSS pixels wide, zoom to 200%. Repeat at 320 × 568 and 375 × 667 CSS-pixel viewports.
2. Confirm the labelled Studio navigation is a sticky horizontal strip below the header and appears before workspace content both visually and in keyboard order.
3. Confirm `Create studio`, import, distill, Wisdom Card, Storyboard, Avatar, and revision actions are not clipped, covered, or available only on hover.
4. Confirm text reflows without page-level horizontal scrolling. Horizontal scrolling is acceptable only inside deliberately wide structures such as the Kanban board or exact diff/code viewers.
5. Confirm toast messages fit within the viewport and do not cover the focused action.
6. In the Incremental Distillation panel, confirm summary tiles reflow to two columns and each unit summary becomes a single readable column without page-level horizontal scrolling. Long IDs and digests must wrap inside their own detail cells.
7. Confirm Card coverage filters collapse to one column, metric tiles wrap, and
   provider provenance becomes a single-column definition list. Long Card,
   revision, model, adapter, and invocation IDs must wrap inside the row.
8. Confirm Blind Review setup panels and A/B samples collapse to one readable
   column, all score/evidence controls remain reachable, long digests wrap, and
   the seal confirmation and action remain visible without horizontal page
   scrolling.

### 5. Reduced motion and contrast

1. Enable the operating system's reduced-motion setting, reload, switch views, hover Cards, and follow a mobile causality link. Confirm no view reveal, hover lift, or smooth scroll occurs.
2. Disable reduced motion and confirm animation does not obscure focus or delay interaction.
3. Inspect secondary navigation numbers, manuscript-unit metadata, Experience timestamps, placeholders, focus outlines, and disabled controls in the browser's contrast tool. Normal text should meet 4.5:1; large text and essential graphical focus indicators should meet their applicable AA threshold.
4. If forced-colors/high-contrast mode is available, confirm focused controls, selected states, and native form fields remain perceivable.

### 6. Console cleanliness after interaction

Clear the Console, then repeat project creation/selection, import, distillation,
Card opening, Storyboard selection/revision, causality selection, one Blind
Review session through seal/replay, and a failed validation. The pass condition
is no uncaught exception, unhandled rejection, missing-element error, CSP
violation, or accessibility-related browser warning. Network/API responses that
intentionally represent a tested validation failure should be recorded
separately from client defects.
