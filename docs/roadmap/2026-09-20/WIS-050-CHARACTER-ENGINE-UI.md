# WIS-050 — Character engine and arc workspace

Date: 2026-09-20 PDT  
Truth class: implemented, fixture-executed, and live-browser-executed  
Human boundary: operational proxy profile text only; no genuine human literary, canon, characterization-quality, or audience evidence was used

## Result

The Story World Character tab is now a focused resident-list and dossier
workspace over existing Character Story Objects. It reuses the durable
`story_object_revisions`, `story_edges`, character-coreference, and
knowledge/belief records rather than creating a parallel character store.

Goals, needs, fears, identity commitments, coping strategies, and a five-part
arc are editable. Save requires the exact current revision ID and appends a
`human-asserted` Character Story Object revision attributed to the authenticated
requester. Stale writes fail with `409`; unknown fields and caller-supplied actor
authority fail closed; identical profiles do not create duplicate revisions.
Source references are carried forward unchanged.

Relationship entries cross-link to their counterpart Story Object. Character-
bound knowledge entries preserve their exact claim truth state, epistemic state,
model revision, record digest, and time reference, and link back to the project
Memory Inspector. Coreference aliases and clusters retain their source store's
non-canon truth boundary. None of those linked stores can be changed here.

## UI and recovery evidence

The workspace exposes loading, empty, unavailable, dirty, saving, saved,
stale-write, integrity/error, and retry states. Source evidence and the complete
immutable revision timeline stay open beneath the editor. Native buttons,
visible focus, live status regions, one-line-per-value guidance, explicit
authority text, and read-only empty-state wording make the state legible without
requiring the technical receipt first.

Live loopback browser execution on the exact working tree and a synthetic
84-word manuscript established:

- two resident characters loaded with truth state, revision, completeness, and
  model confidence clearly separated;
- one profile edit appended revision 2 with goals, coping strategy, and arc
  change, while source remained unchanged;
- revision 2 visibly names `human-character-profile-edit` and
  `requester:authenticated-api`, with revision 1 and its parent link retained;
- source evidence remained six recorded name references and the UI explicitly
  reported missing knowledge/coreference as absence, not a negative inference;
- at a 390×844 viewport, the page had no horizontal document overflow,
  the Character workspace was one 323px column inside a 367px panel, and both
  resident and dossier panes were 323px wide; and
- keyboard Enter moved selection from Jon Gray to Mara Vale, updated
  `aria-current`, focused the Mara dossier, and retained a visible one-revision
  history.

After the live append, the SQLite fixture still contained exactly one source
document and one manuscript version; only the selected Character Story Object
had gained a second revision.

## Verification

```text
python3 -m unittest \
  tests.test_character_workspace tests.test_character_engine_ui \
  tests.test_core tests.test_api tests.test_selection_inspector_ui \
  tests.test_character_coreference tests.test_knowledge_belief_state \
  tests.test_memory_inspector_ui tests.test_public_docs_surfaces \
  tests.test_public_docs_ui tests.test_desktop_package \
  tests.test_stack_parity

Ran 61 tests in 15.199s — OK

node --check web/app.js
node --check web/character-engine.js
python3 -m py_compile hapa_wisdom_studio/character_workspace.py \
  hapa_wisdom_studio/server.py
python3 -m json.tool schemas/character-profile-revision-request.schema.json
python3 -m json.tool hapa-node.json
git diff --check
```

Evidence is synthetic fixture, automated contract, and live operational-proxy
evidence. It verifies storage authority, linkage, rendering, interaction,
responsive behavior, stale-write recovery, and source preservation. It does not
measure character depth, arc quality, literary quality, genuine human intent,
accepted canon, production scale, provider availability, or Avatar
participation.
