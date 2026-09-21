# WIS-056 · POV and knowledge matrix evidence

Date: 2026-09-20  
Card: `wis-056-pov-knowledge-matrix`  
Authority: implementation and operational-proxy verification only

## Outcome

Implemented an authenticated, read-only point-in-time knowledge workspace over
the existing append-only knowledge/belief ledger. The table-first matrix keeps
narrator, focalizer, character, and reader distinct, preserves explicit unknowns,
protects strategic withholding, exposes evidence-backed structural access-gap
candidates, and verifies immutable history with zero writes.

## Acceptance mapping

1. **Narrator and perceiver are separate**
   - Four non-collapsible matrix columns render narrator, focalizer, character,
     and reader projections at one exact occurrence or hierarchy unit.
   - Character cutoff uses story order; narrator/focalizer/reader cutoff uses
     discourse order. Empty cells say `No recorded state`, not unaware.
   - The live fixture showed five explicit perspective identities across all
     four kinds without merging narrator and focalizer.

2. **POV slips are evidence-backed candidates**
   - A candidate requires exact same-claim narrator `knows`/`remembers` and
     focalizer `unaware`/`forgotten`/`denies` records at the selected point.
   - The UI links exact access IDs and labels the result a structural attention
     candidate—not a confirmed slip, defect, or literary judgment.
   - The separate reader/focalizer query preserves explicit no-literary-effect,
     no-empathy-inference, and no-lie-detection flags.

3. **Strategic withholding is protected**
   - Explicit `secret / withholds` records get a protected state and are not
     silently converted into POV errors.
   - Human-attested deception remains a separate state class; deterministic or
     provider output cannot detect or invent deceptive intent.
   - The live hidden-map claim displayed narrator knowledge, focalizer
     unawareness, reader knowledge, and Jon's protected withholding together.

4. **Scoped residual and successor link**
   - Added authenticated body-free list/model/history/state/irony/ticket/replay
     routes with closed query contracts, exact project scoping, and no browser
     mutation path.
   - `wis-117-portable-export` remains the next dependency-safe queue card.

5. **UI states, provenance, recovery, and evidence class**
   - Loading, empty, no-match, selected, filtered, unavailable/no-fallback,
     stale-source, retry, replay-pending/pass/failure states are explicit.
   - Claim detail exposes access, temporal, source, identity, assertion,
     confidence, provenance, and digest receipts.
   - Exact source open revalidates project, temporal revision/digest, manuscript
     version/digest, hierarchy manifest/projection, unit ID/digest before opening.
   - Conflict tickets are inspectable and review-only; replay verifies the exact
     head, deterministic chain, zero writes, and no canon/head mutation.

## Product and API files

- `hapa_wisdom_studio/knowledge_belief_state.py`
- `hapa_wisdom_studio/knowledge_state_surfaces.py`
- `hapa_wisdom_studio/server.py`
- `web/pov-knowledge.js`
- `web/pov-knowledge.css`
- `web/index.html`
- `web/app.js`
- `docs/POV_KNOWLEDGE_MATRIX.md`
- `docs/KNOWLEDGE_BELIEF_STATE.md`
- `docs/API_CLI_UI.md`
- `docs/roadmap/2026-09-20/UI_SPEC.md`
- `hapa-node.json`

## Automated verification

Commands covered knowledge core, authenticated surfaces, POV UI, temporal API/UI,
Promise threads, server security, release documentation, stack parity, and the
existing Memory Inspector.

Result: **31 focused tests passed in 5.434 seconds** after the final responsive
fix; the earlier broad regression batch added **45 passing server/security/
release tests**. JavaScript syntax, Python compilation, node manifest JSON, and
whitespace checks passed.

## Live browser verification

Runtime: loopback Studio at `http://127.0.0.1:8822/#view-story`, project
`project-dc2d65d1e0fc4e68`, knowledge record digest
`df9d6192cffd39e8439a8afd30c4e50afbeab0f12797e06058a6322b447f6c34`.

Observed through the actual API and browser UI:

- Four claims, nine immutable access states, all four perspective lanes, five
  explicit perspective identities, and three deterministic conflict tickets.
- One narrator/focalizer structural candidate visibly protected by Jon's exact
  withholding record, plus one reader/focalizer dramatic-irony candidate.
- Belief, memory, knowledge, unaware, and withholds states retained separately.
- Exact knowledge evidence opened the digest-validated manuscript Scene; no
  approximate source jump was used.
- Replay verified one immutable revision, deterministic custody, zero writes,
  and no canon or accepted-head mutation.
- At 390×844: document `375/375`, Story view `375/375`, panel `341/341`; only
  the intentional semantic matrix scroller remained wider (`1000/282`).
- Browser console warnings/errors: zero.

## Evidence truth boundary

- **Implemented:** yes, including API, UI, manifest, documentation, and tests.
- **Live executed:** yes, against a local SQLite database, HTTP server, and
  browser at desktop and 390×844 sizes.
- **Fixture evidence:** the claims, access states, identities, conflicts, and
  source/temporal bindings are synthetic evaluation records over exact local
  manuscript text.
- **Operational proxy:** browser walkthrough, filtering, matrix/detail/ticket
  navigation, exact source validation, responsive containment, and replay.
- **Not claimed:** genuine human literary or usability judgment, confirmed POV
  defect, actual reader response, empathy inference, automated lie detection,
  canon decision, real-model quality, or Avatar participation.
