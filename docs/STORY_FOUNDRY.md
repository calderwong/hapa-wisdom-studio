# Story Foundry

Status: local prototype; authored planning and fiction custody. Owner: Hapa
Wisdom Studio. UI, authenticated API and JSON CLI share `StoryFoundry` and the
existing Studio database. This is a native section, not a separate application.

Calder requested a third-pass science-fiction narrative, a top-down writing room,
character development, song and lore seeds, accessible life questions, and a
pipeline that can recover after interruption. The workspace preserves those
working materials and the human–author conversation across many revisions.

## UI

Open `/#story-foundry/PROJECT/overview`. The eleven sections are Overview, Plot,
System & progression, Continuity & Wiki, Concept map, Chapters, Characters, Songs & Lore, Questions,
Discussion and Progress. The
optional final route component selects a stable record ID. A section has a
searchable outline; character and song/lore sections distinguish story material
from the full registry/album seed inventory. Plot defaults to plans and acts,
with separate Wisdom-findings and all-record filters. The existing reader is
labeled **Drafts & reviews**; its historical routes remain available beside the
new authored writing room.

Chapter prose is primary. Planning fields, source intake and technical receipts
remain secondary. Every record supports notes, replies, corrections and an
attributed content revision. Earlier prose can be selected and compared. Questions
have human answer forms with append-only revisions; a changed question makes an
older answer visibly due for review. Human-edited records cannot be silently
replaced by later package imports without an exact current digest binding.

Notes save only on explicit submission. Unsaved notes/answers stay in page memory
while navigating, and a page-exit warning protects dirty input. The interface
reports loading, saving, errors and conflicts. It does not automatically retry
an ambiguous failed mutation: the form retains its idempotency key for an
explicit retry. Source references are inert text, never filesystem read requests.

### System and progression notebook

Open `/#story-foundry/PROJECT/system/RECORD` for the fictional system's proposed
rules, character sheets, Card library, worked encounters and series growth.
Five section tiles show saved-record counts and filter the design notebook.
Search includes titles and short summaries. Filtering preserves the selected
record, even outside the filter, and never replaces its active note or revision
form. The list starts with at most 60 matching records and can show more.
Each design uses the existing full-content reader, current and previous
revisions, comparisons, notes and replies. Source metadata starts collapsed.

Reuse native `plan`, `concept` or `lore` records with:

```json
{
  "graphGroup": "hapa-progression-v1",
  "kind": "character-sheet",
  "truthLabel": "proposal",
  "summary": "A concise description of this proposed sheet."
}
```

The five section kinds are `system-rule`, `character-sheet`, `card-design`,
`worked-encounter` and `series-progression`. Other kinds in the same group remain
visible under **All designs**. Use the ordinary `content` field for readable
Markdown, including sheet or Card-mechanic tables; keep graph links and source
evidence in the existing fields/links contract below. Tables have column headers
and a keyboard-focusable horizontal scroll region for narrow screens. Raw HTML
is escaped. The renderer supports escaped pipes and pipes inside single-backtick
inline code; it is still a bounded Markdown renderer, not full CommonMark.

The UI labels these as proposed fictional rules and initial sheets. It does not
derive levels, experience, ownership or permissions; issue collectible Cards;
alter manuscript prose; or claim runtime capabilities or canon. Card designs in
this notebook are story proposals, not minted or published Hapa Card objects.
No new database, backend route or mutation command is introduced. API/CLI use
the same package and record writer as every other Foundry record.

The Concept map names the group **Hapa · system & progression**. It is the
default only when present and no group has been selected in this page session.
The earlier **M2M · next pass** group remains available; a saved group selection
is preserved. **Explore connections** from the system notebook explicitly opens
the progression group. Links to existing chapters, characters and songs retain
their original records and ordinary reading surfaces.

### Concept map and next-pass planning

Open `/#story-foundry/PROJECT/map/RECORD` to follow a saved idea into songs,
characters, chapter references, proposed scenes and source conversations. The
focused graph shows incoming and outgoing connections; selecting an existing
chapter or character exposes new proposals without revising that existing record.
The expandable relationship list supplies the relation, rationale and optional
source pointers while keeping the record text and discussion easy to reach. It never infers causality from co-occurrence or record order.

Group, record-type, truth-label and text filters narrow the browser. The selected
record stays pinned when outside those filters, and its full detail, revision
history, questions and discussion remain available below the graph. Filtering
changes only the graph, preserving active forms. Revision and checkpoint drafts
also survive in-page navigation with their original optimistic digest; they are
not rebased silently onto newer source. Drafts remain page-memory only. The map
uses ordinary keyboard links, visible focus, stationary graphics, responsive
columns and progressive record/connection lists. There is no animated layout,
background discovery, provider invocation or manuscript mutation.

Planning packages reuse the existing record contract. Scene briefs are `plan`
records with `fields.kind: "scene-proposal"`; chapters keep their existing IDs.
A concept or brief can carry:

```json
{
  "graphGroup": "m2m-next-pass",
  "truthLabel": "inference",
  "summary": "A short explanation of the idea.",
  "conceptIds": [],
  "songIds": ["song-example"],
  "characterIds": ["character-example"],
  "chapterIds": ["chapter-example"],
  "sourceIds": ["source-example"],
  "relationships": [{
    "targetId": "song-example",
    "relation": "suggests a shared invitation",
    "rationale": "The proposed scene develops this interpretation.",
    "truthLabel": "proposal",
    "evidence": [{
      "sourceId": "source-example",
      "locator": "Message 2, paragraph 3",
      "quote": "A short source excerpt, when appropriate."
    }]
  }]
}
```

Put referenced IDs in the record's existing `links` array so the owner validates
project membership. Explicit relationship labels are `source-evidence`,
`inference`, `proposal` or `fiction`. They are author classifications, not an
independent fact check, literary acceptance or canon promotion. Typed ID arrays
and plain links receive the weaker **Record association** label. If an explicit
relationship already joins the same pair, these generic references do not add a
duplicate. Legacy narrative/registry `relationships` fields without the graph
`targetId` contract remain ordinary dossier metadata; they are not reinterpreted.
Unresolved or malformed graph references are visibly counted rather than guessed.
Source excerpts and locators are escaped inert text; the browser neither fetches
external material nor reads paths from metadata.

The shared compact Foundry projection exposes these map fields with the existing
10,000 serialized-character limit per field. Longer content stays in full record
detail. `mapMetadataOmitted` names oversized map fields, and the UI warns that the
map is incomplete and links the affected records. Keep relationship arrays small
and put extended analysis in `content`. No new table, mutation route or graph
shadow store exists. API/CLI packages, current projection and record detail share
the same append-only writer, recovery and human-edit guards.

Focused synthetic verification covers incoming links, explicit/association
separation, group isolation, legacy dossiers, inert hostile text, visible
omissions, bounded lists, selected-record retention, discussion targets and
unsaved revision digests. These checks do not validate the author's interpretation
of a source conversation.

### Kindle / EPUB download

**Download EPUB** in the toolbar exports the current saved chapter revisions in
their linear order, with part headings, a linked table of contents, chapter
breaks and reflowable typography. Use the resulting `.epub` with Amazon's
[Send to Kindle](https://www.amazon.com/sendtokindle). EPUB is an accepted
Send to Kindle format; direct USB EPUB support is not asserted. Export does not
upload anything or contact Amazon. The existing Progress JSON export still
contains the complete writing room and history.

The book contains chapter prose and titles plus referenced part titles. It
excludes plans, questions, answers, discussions, critiques, character dossiers,
registry inventories and source paths. Unsaved form edits are not included.
Every planned chapter must have nonempty prose and a drafted, reviewed or
needs-revision status; an unfinished sequence returns a clear error instead of
silently omitting chapters. Dependency drift remains a revision concern and
does not prevent exporting the current draft.

The shared builder takes a consistent read snapshot, verifies saved history,
and generates a self-contained EPUB 3 ZIP in memory. It preserves paragraph
and stanza breaks, emphasis, scene breaks, headings, basic lists/tables and
literal code. Raw HTML remains inert text; Markdown links/images export their
visible label without fetching or embedding resources. Duplicate first chapter
headings are removed only when their normalized text matches the saved title.
Unsupported XML control characters fail visibly. This is a bounded Markdown
renderer, not a full CommonMark or illustrated-book conversion engine.

EPUB navigation includes both EPUB 3 nav/landmarks and an NCX. Each chapter has
its own XHTML spine item. The filename includes a content snapshot digest so
successive exports can be distinguished. No author identity is inferred from
characters or project names. Export performs no manuscript or record mutation.
Verification covers XML/ZIP structure, resource/spine/TOC completeness, Unicode,
privacy boundaries, exact current revisions, concurrent-save consistency, CLI
dry-run/no-overwrite behavior and authenticated browser download. Actual Kindle
device rendering and Amazon conversion require a separate reader test.

## Package contract

```json
{
  "schemaVersion": "hapa.story-foundry-package.v1",
  "packageId": "story-third-pass-plan-v1",
  "title": "The Story of Hapa — Third pass",
  "summary": "The narrative premise and current writing intention.",
  "records": [
    {
      "id": "chapter-01",
      "type": "chapter",
      "title": "The First Crossing",
      "content": "Actual authored Markdown prose goes here.",
      "status": "drafted",
      "order": 1,
      "fields": {"pov": "Calder", "prerequisites": []},
      "links": []
    }
  ],
  "sources": []
}
```

Required package fields: schemaVersion, packageId, title, records. Optional:
summary, sources, expectedRecordDigests. Each record requires id, type, title,
content; status defaults to reference, order to zero, fields to an empty object,
and links to an empty array. IDs are stable opaque ASCII identifiers (letters,
digits, dot, dash and underscore; 200 characters maximum).

Record types: plan, act, chapter, character, song, lore, concept, question,
critique, source and checkpoint. Statuses: planned, drafting, drafted, reviewed,
needs-revision, open and reference. `answered` is reserved; question completion
comes from actual human answer events. `reviewed` is an authored workflow label,
not an assertion of independent acceptance or a literary quality verdict.

Character fields can include origin, motivation, honor, invariant, humor, arc,
memories and relationships. Chapter fields can include act, pov, songIds,
characterIds, conceptIds, loreIds, prerequisites, causalTurn and exitState. Public
structured metadata remains flexible; hidden model reasoning is not stored.
Links resolve to actual records in the package or the existing project. Chapter
orders are positive and unique. Prerequisites name earlier chapters only.

Each source entry has exactly label, path and sha256. The path is an inert local
reference; neither import nor HTTP reads dereference it. The CLI records the
exact imported file's SHA-256 separately. Inputs are local authored material;
the Studio does not claim it independently verified a registry or performed a
provider invocation.

One package accepts up to 2,000 records. A record allows up to 4 MiB of content
and 1 MiB of metadata; the HTTP transport allows 16 MiB per request. These are
bounded request limits, not a novel word-count cap. Successive packages can add
arbitrary further chapters and revisions. Main list projections omit full prose
and heavy source metadata; opening a record retrieves its detail/history.

Use a new packageId for a genuine revision. An exact retry of the same package
and imported actor label deduplicates; reusing its key with changed bytes or
attribution fails. When replacing a record last edited by the human browser,
include `expectedRecordDigests: {"record-id":"CURRENT_RECORD_SHA256"}` after
reading and integrating that revision. A supplied stale digest always fails.

## Owner interfaces

Authenticated HTTP:

* `GET /v1/projects/PROJECT/story-foundry` — current compact projection.
* `GET .../records/RECORD` — full record, every revision, diffs and discussion.
* `GET .../replay` — read-only integrity audit.
* `GET .../export` — full projection and immutable event history.
* `GET .../book.epub` — current manuscript as an authenticated EPUB attachment;
  no query fields or request body. Response includes `X-Story-Chapters` and
  `X-Story-Snapshot`. Errors remain typed JSON, including empty/incomplete books.
* `POST .../story-foundry` — exactly `{ "commands": [...] }`.

Each command is `{schemaVersion:"hapa.story-foundry-command.v1",kind,
idempotencyKey,data}`. Supported kinds are package-imported, record-revised,
note-added, answer-added and checkpoint-added. Package imports carry
`{package,sourceDigest,actorLabel}`. Record revisions carry
`{record,expectedRecordDigest,reason}`. Notes carry
`{recordId,body,supersedesEventId,replyToEventId?}`; null recordId addresses the
whole story. Answers additionally require questionRecordDigest and bind the
latest answer with supersedesEventId. Only the authenticated browser human can
write a personal answer. API/CLI authors may add notes, never impersonate the
user. Checkpoints carry `{label,summary,nextAction,recordIds,expectedTailDigest}`.

```bash
python -m hapa_wisdom_studio.story_foundry_cli --db DB import \
  --project PROJECT --file authored-package.json --actor-label "Codex author"
python -m hapa_wisdom_studio.story_foundry_cli --db DB --dry-run import \
  --project PROJECT --file authored-package.json --actor-label "Codex author"
python -m hapa_wisdom_studio.story_foundry_cli --db DB list --project PROJECT
python -m hapa_wisdom_studio.story_foundry_cli --db DB show --project PROJECT --record chapter-01
python -m hapa_wisdom_studio.story_foundry_cli --db DB resume --project PROJECT
python -m hapa_wisdom_studio.story_foundry_cli --db DB replay --project PROJECT
python -m hapa_wisdom_studio.story_foundry_cli --db DB export --project PROJECT
python -m hapa_wisdom_studio.story_foundry_cli --db DB epub --project PROJECT --output novel.epub
python -m hapa_wisdom_studio.story_foundry_cli --db DB append --project PROJECT --file commands.json
```

Dry-run uses a consistent temporary SQLite backup. The original store is not
initialized or written. CLI commands require an existing Studio database/project.
EPUB CLI output is a JSON receipt; `--output` writes the binary book to a new
operator-selected file and refuses to overwrite any existing file. With the
global `--dry-run`, it validates/generates in memory without writing that file.

## Durability and recovery

`story_foundry_events` is an append-only owner table in the real Studio database.
SQL triggers forbid updates/deletes. Every command binds an idempotency key,
authenticated actor, request digest, previous event digest and exact payload.
The corresponding Studio event contains only event identity, sequence and
digest. A transaction appends the entire command batch or nothing. Projections
can be reconstructed by replaying events in order; replay also checks lineage
and the mirrored owner event. Drafts and plans never move the accepted manuscript
head, rewrite a prior manuscript, promote canon, accept a critique or claim
Avatar participation.

Each changed chapter records the prerequisite revision digests present when
it was written. Later changes make affected downstream chapters visibly stale.
The resume projection identifies the latest written chapter, first unfinished
or stale chapter, unfinished prerequisites, open questions and checkpoint.
Resume performs verification and returns instructions; it launches no worker,
schedule, model, service or background process. A supplied chapter marked
drafted/reviewed/needs-revision must actually contain text. There is no word-count
or quality inference from a status label.

The external file authoring pipeline can prepare chapters and packages, then
import through this canonical writer. File artifacts are source inputs; this
SQLite history owns the shared UI conversation and saved projections. Read the
current human responses before generating another package. A fresh head digest
only prevents a race; it is not permission to overwrite a human edit already
present. A file author should compare the proposed record, current owner head
and last actually imported authored record, preserve human-only changes, and
report concurrent author/human changes for integration before binding the new
expected digest. Notes and answers remain independent event records.

## Browser safety

Foundry uses an empty-body `POST /session/first-party`, requiring a literal
loopback Host, exact matching Origin, `Sec-Fetch-Site: same-origin` and
`X-Hapa-Intent: first-party-session`. It issues the existing bounded HttpOnly,
SameSite=Strict session and session-bound CSRF cookie. A session secret never
enters JavaScript, static files, URLs, status or logs. Browser writes keep
Origin/CSRF checks. API/CLI use bearer authority without human impersonation.
Only a typed pre-dispatch authentication/CSRF rejection allows one coalesced
session refresh and retry. Transport/server failures do not trigger retries.
Legacy Studio bootstrap behavior remains outside this new route's scope.

## Installation and verification

`scripts/install_story_foundry.py` stages or installs narrowly matched server,
index and boot additions plus the four owner modules and three UI assets.
It preserves unrelated installed-release code. Installation requires a fresh
private backup directory, backs up every replaced file and uses atomic file
replacement with an exact before/after hash receipt. It does not restart the
service or write the database. Coordinate a verified service restart separately.
Before live import, create a consistent SQLite backup and test the package on it.

Verification covers transaction rollback, exact retries, SQL immutability,
project isolation, no manuscript/Card mutation, restart recovery, note replies,
human-only answer corrections, question drift, human-edit conflict protection,
chapter dependency drift, diff history, heavy-catalog lazy projection, CLI
dry-run and recovery, first-party bootstrap failures, CSRF and actor binding.

Process review: the implementation/CLI/installer create no subprocess or worker.
The HTTP fixtures create one loopback serve thread and at most one simultaneous
request thread, with sequential requests and five-second deadlines. Cleanup
shuts down/closes the server, joins within three seconds, asserts return to the
original thread baseline and removes its temporary database. Tests are file
based; no inline evaluator spawns workers. Sandbox socket binding needed a
readily approved bounded escalation; source-only tests ran without it.

Standards receipt: shared grounding, Agent Start, Hapa Protocol Standards and
Process Boundary Safety were freshly read on 2026-10-02. Canonical source was
clean at `1a99f0c`; work took place in a dedicated local clone under the active
third-pass task's `studio` directory. Owner README/AGENTS were read in full.
Scoped team ownership and root integration are recorded in the task's pipeline
documents. Overwatch reconciliation, canonical delivery, runtime installation
and Second Brain indexing are separate delivery states; this document does not
claim those operations occurred.

## Scoped discovery indexing

`docs/story-foundry-index.json` selects this source-owned contract for the
existing Second Brain `protocol_catalog.py` owner CLI. Run its read-only
dry-run, then bounded apply, check and exact article readback. The retrieval
slug is `hapa-wisdom-studio-story-foundry-v1`; source Markdown stays authoritative.
The catalog path launches no worker or broad corpus refresh. Task-specific
manuscript counts, deployment receipts and private source paths belong in a
separate local handoff rather than this public-source contract.

Delivery note, 2026-10-02: the native section was integrated into the canonical
Studio source and installed into the existing local runtime. This describes a
local prototype with focused verification, not literary acceptance, canon
promotion, Overwind acknowledgement or a production-readiness guarantee.

## Kindle mail delivery

The Foundry toolbar includes **Send to Kindle** and **Kindle settings**, alongside
Download EPUB. A separate `hapa.story-delivery.v1` owner stream stores preferences,
immutable EPUB attachments, per-recipient queues and Gmail receipts. Manual
requests queue the saved book; optional automatic queuing happens only at an
explicit `draft-completed` event binding current chapter heads and book snapshot.
Package imports and ordinary saves do not declare completion. Repeated completion
and clicks deduplicate by project, book snapshot and recipient. An interrupted
send is never automatically repeated.

The active writing workflow supplies the Gmail transport once when finishing
the manuscript. The previous Codex heartbeat was removed at Calder's request;
do not use recurring chat jobs or replacement polling for app completion events.
Studio records the trigger/outbox but cannot call the Codex Gmail connection on
its own. Queued requests require an active authorized handoff. Sent means Gmail
accepted the message, not verified Kindle-device delivery. The
operator's recurring project/account/destination authorization is a named
Kindle-only scope, not an expansion of generic Tool Authority. See
[Kindle delivery](KINDLE_DELIVERY.md) for the shared UI/API/CLI contract,
completion gate, cancellation, payload relay and recovery rules. Private
addresses, manuscript bytes and task-specific provider receipts remain outside
Git. This domain does not alter Foundry prose, plans, critique or canon.


## Continuity and writing stewardship

`/#story-foundry/PROJECT/continuity` adds a native event ledger, historical
character sheets, typed living wiki, exact-book 160-Card review tracking and
protocol/seed navigation. Its five typed record kinds remain in this owner
stream, with validation on both specific and generic write paths. Atomic batches
can save prose and declared continuity together. Explicitly tracked editions
can require current scene checkpoints and book reviews before completion;
rehearsal and legacy work are not silently opted in. See
[Story continuity](STORY_CONTINUITY.md) for schemas, UI/API/CLI queries,
disclosure boundaries, process limits and writer duties.


## Knowledge kept current during writing

Use [Write-time knowledge](WRITE_TIME_KNOWLEDGE.md) at meaningful scene/chapter
boundaries. Explicit prospective policies require changed prose and its knowledge
transaction in one package; blocked saves remain recoverable and cannot claim
readiness. Exact retries deduplicate; pending semantic proposals remain distinct
from applied state, shared review and canon. Author packets surface source drift
and pending reliance before the next writing step.


The explicit [writing discovery delivery](WRITING_DISCOVERY_DELIVERY.md) wrapper
adds an exact consumed-packet/tail guard before the coherent source append, then
attempts only named saved outboxes through the existing scoped owner catalog.
Source commit and destination acknowledgement have separate receipts. It adds
no background generator, daemon, canon promotion or credential bridge.
