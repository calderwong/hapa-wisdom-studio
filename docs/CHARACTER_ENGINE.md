# Character engine and arc workspace

The Character tab is a focused, project-scoped workspace over existing durable
records. It does not introduce a second character store.

The resident list shows current Character Story Objects. Selecting one loads
its current profile, complete immutable revision chain, source references,
active Story Edge relationships, character-bound coreference aliases, and
latest character-bound knowledge/belief model revisions. Empty and unavailable
states are explicit: missing epistemic records never mean that a character
knows nothing, and missing aliases never imply identity certainty.

Goals, needs, fears, identity commitments, coping strategies, and the five-part
arc can be edited. Save calls the project-scoped profile endpoint with the exact
current revision ID. A stale write returns `409` and must be reloaded. A
successful change appends a `human-asserted` Story Object revision attributed
to the authenticated requester. An identical profile creates no duplicate
revision.

## HTTP surface

- `GET /v1/projects/{projectId}/characters`
- `GET /v1/projects/{projectId}/characters/{characterId}`
- `POST /v1/projects/{projectId}/characters/{characterId}/profile-revisions`

Reads accept no query fields. The write accepts exactly
`expectedRevisionId` and `profile`; caller-supplied actor or truth attribution
is rejected. The profile contract is
`schemas/character-profile-revision-request.schema.json`.

Relationships, coreference, knowledge/belief, source, manuscript, accepted
head, and canon are read-only in this workspace. Their original truth boundary,
revision IDs, record digests, source references, and authority remain visible.
Cross-links navigate to the counterpart Story Object without changing either
record.

The two-pane desktop layout becomes a single column below 900px and remains a
single 390px-wide column on narrow screens. All resident rows and cross-links
are native buttons; loading, empty, error, stale-write, retry, dirty, saved, and
read-only states are announced in place. Reduced-motion preference disables
workspace scrolling animation.
