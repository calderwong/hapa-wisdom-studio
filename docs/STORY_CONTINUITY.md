# Story continuity, living wiki and writing stewardship

Status: local prototype. Owner: Hapa Wisdom Studio / Story Foundry. This is an
additive authoring surface inside the existing app and append-only owner store.
It does not publish Cards, promote Hapa-wide canon, execute a model, start a
writer or schedule work. Historical manuscript records remain intact.

## Human workflow

Open `/#story-foundry/PROJECT/continuity`. **Continuity & Wiki** contains events,
character sheets, wiki pages, book reviews, protocol references and a source
seed shelf. Select an edition and either the current editorial history or an
earlier saved sequence. Reader book/chapter/scene cuts and character experience
cuts answer different questions. Previous/next controls change the inspection
point; they never undo a saved event.

The character inspector shows known state, applied changes, reasons, evidence
and unresolved precondition conflicts. A baseline that has not established XP
does not become XP zero. The wiki supports type/search filters, full Markdown
pages, existing revision history and discussion, and a bounded Add wiki page
form. Live record editing keeps optimistic digest checks and explicit submission.
Historical and reader-cut views are read-only and hide current discussion that
might disclose later material. Source paths remain inert; there is no arbitrary
filesystem-serving route or automatic media fetch.

Ordinary Foundry records with `fields.kind` equal to `writing-protocol` or
`continuity-seed` appear in the protocol/seed sections. They retain source
ownership, inspected revision, useful interpretation and proposed story use.
Source art, lore and generated character sheets are inspiration rather than
automatically accepted mechanics or claims about current runtime behavior.

## One coordinate protocol, separate orders

An event names continuum, world/domain, timeline/worldline, place, optional
spatial frame, clock/epoch and local time. Named IDs or explicit unknowns are
preferable to invented precision. Optional geographic axes/units and local
uncertainty/interval fields preserve measurement context.

Keep five orders separate:

1. Local clock order within a comparable reference domain.
2. Explicit causal dependencies, represented by acyclic earlier-event links.
3. Each person's unique subjective sequence and optional experienced duration.
4. Reader book/chapter/scene order within an editorial edition.
5. Append-only author revision sequence, inspected with `asOfSequence`.

An editorial rewrite is not a fictional universe fork. A future-world letter
can be composed before its receipt causally while its printed calendar year is
larger. No universal date sorting or automatic global clock conversion is
claimed. Authors document bounded clock mappings and their uncertainty in
reference pages; this prototype is not a general physical time simulator.

## Native typed records

Use the ordinary Foundry record fields (`id`, `type`, `title`, `content`,
`status`, `order`, `fields`, `links`). The new validated payload lives at
`fields.continuity`, with `schemaVersion: "hapa.story-continuity.v1"`.

| `fields.kind` | Purpose |
| --- | --- |
| `continuity-edition` | Explicit rehearsal/tracked mode, book/chapter membership and completion-gate opt-in |
| `continuity-wiki` | Character, place, skill, mechanic, term, faction, culture, economy or item; validity and source links |
| `continuity-event` | Coordinates, reader position, participants, causal links, used definitions, evidence and state deltas |
| `continuity-scene-checkpoint` | Exact chapter binding, event/introduced/used IDs and draft/ready status |
| `continuity-review-manifest` | Frozen book and series bindings, all 160 Card revisions, both scopes of assessment and macro synthesis |

Schemas and runtime validators define the complete accepted envelope. The
ordinary owner import/revision path invokes validation, so using a generic
package does not evade the typed-record checks. Sources and links stay in the
same project. A batch can contain prose, wiki pages, events and a scene checkpoint
with one atomic owner append.

## State replay

A character wiki may define an explicit initial state or inherit a justified
fork state. Events contain `set`, `increment` or `remove` deltas with expected
prior value, reason and exact evidence. Supported domains include XP/level,
skills, mastery, cultivation, attributes, resources, prepared deck, inventory,
conditions, knowledge, relationships, promises, embodiment and local availability.
Unknowns stay absent. Map-domain keys may name a skill/entity or a bounded
authored label. A mechanic revision can be bound explicitly.

Replay compares prior values before applying a change and reports conflicts.
Idempotent owner retries cannot award the same event again. XP does not
automatically raise level, recharge a device or heal an injury; the author must
record the separate demonstrated gate or supplied change. Validation is not an
omniscient game master and does not determine whether an authored challenge
deserves a literary or philosophical reward.

Forks inherit only the supported epistemic/learned fields from the exact parent
experience cut. Physical inventory, resources, relationships, promises,
attributes and embodiment are not automatically duplicated. The inspector names
inherited and excluded domains. Further local allocations require explicit
events; reading another branch's experience does not sum their XP.

Corrections append revisions. Full editorial/as-of inspection preserves old
records; reader cuts use disclosure-safe versions. Later wiki body or baseline
revisions need a disclosure point, otherwise earlier safe material is selected
and a disclosure gap is reported. Author-declared disclosure boundaries still
need literary review; software cannot recognize every spoiler hidden in prose.
Previous/next navigation may carry the next stable event identifier as a
navigation reference, but does not include its future prose or state before
the user advances.

## Writer duties and readiness

Before a scene, retrieve current human discussion, relevant high-level plan,
the last coherent checkpoint, entry sheets, local place state, operative
skills/mechanics and selected source seeds. After drafting, audit introductions,
movements/messages, resource changes, injuries, knowledge and relationships.
Register new skills and mechanics with their costs, limits and demonstrations;
give places physical texture, economy, culture and changing history.

A ready checkpoint binds exact current chapter content and declared events and
references. Missing or stale evidence and invalid state progression remain
visible. This validates declarations, not automatic entity extraction: the
writer must still identify every consequential fact in the prose. A quiet
scene can declare no state changes without inventing XP.

At book close, pin the exact manuscript, series/intentions and all 160 current
Wisdom Card revisions. Each Card needs a book assessment and a series assessment,
diagnosis, priority, proposed action, preservation note, success test, reasoned
disposition and evidence or a candid applicability/gap explanation. The
structured fields include applicability, strength, concern, counterevidence and
evidenceGap. Active assessments require exact evidence; a not-applicable Card
needs that explicit disposition and reason; insufficient evidence requires a
deferred disposition and a stated gap. Edition `seriesRecordIds` names the
nonempty series-intent context that must also be pinned for readiness.
A pending template is not a performed review.

Synthesize the complete feedback, choose bounded changes, append revisions and
reassess affected evidence. Changed book or declared series bindings make the
old manifest stale. Readiness requires full coverage and resolved dispositions,
not acceptance of every recommendation. The gate checks contract completeness;
literary judgment, evidence interpretation and full reading are duties of the
actual reviewer.

Only explicitly tracked editions with completion gating enabled participate in
the new completion check. Rehearsal examples cannot claim readiness for an
unwritten novel or block an existing legacy draft's separate workflow. No
ordinary save triggers mail. Follow the existing completion and Kindle contract
only when a complete writing pass is authorized and verified.

## API and CLI parity

All routes below are authenticated beneath
`/v1/projects/PROJECT/story-foundry/continuity`:

- `GET /` — edition/event/wiki/checkpoint/review projection.
- `GET /records/ID` — exact selected record and allowed history/discussion.
- `GET /state` — state at a reader or subjective cut.
- `GET /review-template` — exact native 160-Card pending template.
- `GET /export` — JSON or NDJSON for future writers/canon keepers.
- `POST /validate` — read-only preview of declared records.
- `POST /` — ordinary owner command batch, with existing actor/CSRF/idempotency.

Queries are closed. Projection/detail/export accept `editionId`,
`asOfSequence`, `book`, `chapter`, `scene`; export adds `format=json|jsonl`.
State requires `editionId` and `characterId`, with `cut=reader|subjective` and
either reader coordinates or `sequence`, not both. Review-template requires
`editionId` and `book`. Validation accepts exactly `{ "records": [...] }`.

The Foundry CLI adds `continuity`, `continuity-show`, `continuity-state`,
`continuity-export`, `continuity-review-template` and `continuity-validate`.
Use `--help` for closed query flags. Ordinary `import` and `append` own writes;
their global `--dry-run` validates on a consistent temporary database copy.
An NDJSON export is a bounded inspection result, not a substitute for the
complete immutable Foundry event archive needed for authoritative recovery.

## Durability, process and delivery boundaries

No new database, index daemon, provider or scheduler exists. Source files and
private manuscript/seed packages remain separate. Runtime deployment must
include both continuity owner modules and the existing Foundry web assets.
The scoped installer preserves before-images, writes atomically and does not
restart services or mutate the database. Coordinate the existing service restart
separately and verify both the authenticated UI and owner replay.

Tests use file-based synthetic fixtures; no real manuscript, provider or email
transport participates. Core replay creates no child processes. HTTP fixtures
bound and clean up their loopback serving threads. Native-seed checks use a
consistent private database copy before live owner import. Contract validity
and local verification do not establish Hapa-wide canon or publication.


## Write-time knowledge gate

[Write-time knowledge](WRITE_TIME_KNOWLEDGE.md) makes the existing stewardship
loop prospective and executable. The same Foundry atomic package can bind prose,
scene checkpoints, dependency/change digests, domain coverage and review status.
Pending proposals do not alter state replay. The new authenticated author packet
route is `GET /continuity/writing-packet`; the CLI is
`continuity-writing-packet --edition EDITION --chapter-id CHAPTER --project PROJECT`.
Full API parameters, claims and remaining work are in the owner protocol.
