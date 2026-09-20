# Memory Experience browser

The Experience view is the read-only, no-model browser for the Studio's single
append-only memory store. It makes provider coverage, actual message and tool
counts, import phases, bounded source episodes, partial-order parent links, and
the distinction between source time and ingestion time visible in one place.

## Semantic zoom

The navigation path is `memory root → import phase → bounded episode →
exact normalized source`. An import phase is addressed by its immutable
`importId`, not only by a provider conversation ID. Its episode endpoint walks
the import's witness sequence and returns the exact representation bound to
each witness, so a later import or parser representation cannot silently change
what an older phase displays.

Imports created before witness-to-representation links existed remain readable
through their immutable occurrence records. The API and UI label those rows
`legacy-occurrence-record`, expose no witness representation digest, and never
claim an exact historical representation binding.

| Level | Authenticated read | Contents |
|---|---|---|
| Root and phase index | `GET /v1/memory/experience-overview` | Body-free provider/import coverage, episode offsets, memory levels, RGB receipt counts, and sideways references |
| Exact phase episode | `GET /v1/memory/imports/{importId}/occurrences?offset=0&limit=100` | Witness-ordered exact occurrence projections and witness-bound normalized representations |
| Occurrence history | `GET /v1/memory/occurrences/{occurrenceId}` and `/representations` | Stable occurrence and its append-only representation history |

The browser limits each phase episode to 100 witnesses and virtualizes the
table rows. Arrow Up and Arrow Down move through loaded rows. Every exact-source
panel displays role/event type, source order, source time, ingestion time,
parent event, realm, timeline, authority scope, and content digest. Source order
is adjacency; only an explicit native parent reference is presented as causal.

## Sideways navigation and truth boundary

The same overview links to Wisdom-candidate human decisions, governed Card
cases, and structured character-memory states. These links change views; they
do not invoke a provider or create a new memory inference. RGB labels identify
receipt provenance and never imply that a model is an Avatar.

Overview data is body-free. Exact normalized source is returned only after an
authenticated phase-episode read and remains local/private. All routes are GET
operations and pass through the existing bearer-or-session authentication
gate. Browsing performs no source mutation, model invocation, canon mutation,
accepted-state mutation, or external writeback.

## Verification

`tests/test_memory_experience_ui.py` checks semantic-zoom controls,
virtualization, keyboard navigation, RGB labels, responsive/reduced-motion
styles, read-only route use, and manifest registration. Memory operation and
surface tests validate body-free overview behavior and exact import-witness
projection.
