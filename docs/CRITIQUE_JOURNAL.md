# Critique journal · local verified prototype

Wisdom Studio owns this project-scoped journal in the same SQLite database as
its source Card revisions. The native **Experience → Critique journal** panel,
authenticated `/v1/projects/{projectId}/critique-journal` API, and
`python -m hapa_wisdom_studio.critique_cli` all use `CritiqueJournal.append_batch`.
This is a bounded addition to the July owner/runtime, not an implicit merge of
the separate September memory workspace. Hapa Protocol Standards were reviewed
on 2026-10-01; implementation starts from owner checkout d95c4e7.

## Ownership and truth

Original Cards remain source-owned. `catalog-pinned` retains exact immutable
source revision payloads, source/contract digests, and snapshots. It creates no
new Card identity or Card revisions. This is explicitly legacy SQLite custody,
not portable Hypercore custody, Overwind acknowledgement, publication, or canon.

The Card Experience contract forbids raw prose and is not widened here. Semantic
review commands apply to specific native candidate classes; council contracts
require real sealed execution. Neither is repurposed to manufacture participation
or approval. Imported assessments retain their full public vector and five
required artifacts, with `reported-not-runtime-verified` authorship. The importer
makes no provider/council run, utility, pass, or human-acceptance claim.

Manuscript pins retain exact UTF-8 content/hash and a revision label in the owner
journal. They do not import an accepted manuscript version or move an accepted
head. Existing native manuscript/review workflows keep their own authority.
Response summaries and rationale are public inspectable editorial records.
Hidden reasoning and raw assistant scratchpads are rejected.

## Durable contract

`critique_journal_events` is the only new durable table. UPDATE/DELETE triggers
reject overwrites. `(project_id, sequence)` is monotonic and unique;
`(project_id, idempotency_key)` prevents duplicate imports. Each event contains
the command/actor digest, previous event digest, record digest, server timestamp,
and immutable data. A compact causation/correlation pointer is appended to the
existing app event ledger **in the same SQLite transaction**. A failed batch
rolls back all rows and mirrors. Retry the exact command and key after ambiguous
failure; different content or actor with the same key returns 409.

Read models are pure folds of these events; there is no mutable literary verdict
table. Replay checks the hash chain, row/document bindings, exact Card pins,
manuscript hashes, link kinds/scopes, backward references, and ledger mirrors.
No original judgment is erased by a response, correction, or reassessment.

Event kinds:

| Kind | Payload / authority |
| --- | --- |
| `catalog-pinned` | Exact source-owned Card revision snapshots and catalog digest |
| `manuscript-pinned` | Exact content/hash, source label, revision label |
| `source-document-pinned` | Exact public source notes/author-readthrough bundle, digest and role, linked to its exact manuscript pin/hash; no assessment, proposal or human decision |
| `assessment-imported` | Card/revision/source/contract/catalog/manuscript bindings; assessment/run/actor; five outputs, full vector, exact public source record and file receipt |
| `response-added` | Exact finding link, summary and public rationale; optional prior-response supersession |
| `action-proposed` | Proposed action and rationale linked to the finding; never a human decision |
| `decision-recorded` | Browser-session authenticated human's accept/reject/defer, rationale, response link; optional prior-decision supersession |
| `assessment-corrected` | Original manuscript and prior-finding link; corrected public finding retains the old judgment |
| `revision-linked` | Baseline/revised manuscript pins, actual finding and response/action links, exact Unicode passage pairs, summary/rationale |
| `reassessment-imported` | Prior finding → actual response/action → revision → new assessment, with separate original and revised manuscript bindings |

Human accept/reject/defer is session-bound. Bearer/API and local CLI authors are
machine/requester actors and cannot append `decision-recorded`. The UI adds a
response and optional decision atomically. Production imports never fill missing
responses with fabricated approvals. UI fixture responses are kept in disposable
fixture stores and are explicitly labeled as tests.

## Surfaces

**Read the current draft** defaults to a project-scoped intended reading target.
`reading-target-selected` is an additive command kind in the existing append-only
journal, naming the exact manuscript pin/hash, attributed narrative word count,
count method, stage and rationale. It never accepts prose or canon. Actor and
selection history are retained; a later selection references the previous one.
No SQL migration or mutable preference row is needed. A later manuscript pin or
proposal does not move the target. Existing projects without a selection remain
explicitly unselected and retain their prior snapshot fallback.

The persistent **Intended reading draft** banner shows revision, length, stage
and whether the current view is that target or a historical/other snapshot. A
compact actual-event timeline distinguishes initial draft, initial reviews,
rewritten target, reassessments and unapplied alternatives. Historical snapshot
selection preserves the target; returning to the current draft and sidebar entry
use the target. Reading intent is separate from human approval and canon.

Readable chapter text stays primary. Wisdom/critique and exact chapter notes /
references occupy the side panel; prose citation buttons link to those pinned
notes. Missing source aliases remain explicit rather than opening guessed files.
Optional trailing `/{referenceAlias}` on a reader deep link recovers the notes
selection on reload. Full record counters and provenance remain expandable.

**Read & review** is the unified manuscript workspace. Its visible Studio project
entry opens the exact pinned manuscript chapter by chapter beside its source
Cards, five assessment outputs, response rationale and immutable history. Revision
selection retains the original manuscript and judgments. Paragraph markers open
the applicable Card; Card passage links return to the exact chapter and block.
Unresolved references remain visible. Candidate context links do not assert that
an action succeeded. The sidebar reports the selected review snapshot's chapters
independently of native accepted manuscript versions.

The read-only `JournalReader` builds `/reader`, `/reader/{manuscriptEventId}` and
`/reader/{manuscriptEventId}/chapters/{chapterId}` under the authenticated journal
route. It uses the same durable events, adds no table or writer, and returns exact
pinned chapter text with Unicode offsets and stable block identifiers. The UI
escapes source content, renders chapters as prose and keeps full receipts folded.
Its response form uses the same canonical append writer and session authority.
Full Card protocols, assessment vectors, immutable receipt JSON and manuscript
diffs render when their details are opened. The initial inspector renders the
five outputs and history summaries; full durable records remain inspectable.
Selecting an old assessment labels its manuscript and points to the available
reassessment. Passage markers select evidence overlapping that exact paragraph.
Evidence quotations without a unique location remain listed separately from
unresolved revision references, with links back to their assessment.
The reader recognizes the finalized wrappers' `exact_text` quotation field as
well as `quote` and `exact_excerpt`. A marker is emitted only when the exact text
occurs uniquely in the selected immutable manuscript. Reassessment evidence
markers retain the persisted response and revision references. Ambiguous or
missing quotations remain unlocated; no fuzzy alignment or success is inferred.

Unapplied editorial alternatives use the existing `action-proposed` contract;
machine author feedback and bounded plan/comparison document parts use existing
`response-added`. Public JSON rationale receipts preserve exact before/after
prose, source hashes, the pinned basis, actual reassessment lineage, preservation
notes and open decisions. No new durable table/event kind or manuscript pin is
needed. These records never imply applied prose, human choice or reassessment.
The same reader folds them into **Unapplied editorial proposals** and readable
Card history. Full comparison parts are joined only when all parts and their
exact source digest validate. Partial documents remain explicitly unavailable.
Opening a plan/alternative preserves the selected chapter and manuscript.
Stable routes use
`/#read-review/{projectId}/{manuscriptEventId}/{chapterId}/{cardId}/{findingEventId}/{blockId}`;
trailing selections may be omitted. A direct reader route boots this workspace
without requiring unrelated capability/provider panels to load first.

| Surface | Read / write |
| --- | --- |
| GET journal root | 160-card roster when pinned; missing assessments, response/decision counts, outstanding **historical** findings, manuscript pins, journal tail |
| GET `/cards/{cardId}` | Source Card, all findings/responses/decisions, exact manuscripts, revision diffs and passage pairs |
| GET `/events/{eventId}` | Stable scoped immutable event |
| GET `/replay` | Read-only integrity and lineage verification |
| POST journal root | Closed `{ "commands": [...] }` envelope; actor bound by server authentication |
| UI deep link | `/#critique/{projectId}/{cardId}/{findingEventId}` opens the native Experience panel, preserving the exact historical assessment selection |

UI search/status filters show absence instead of placeholder passes. Required
outputs, full evidence/vector, original Card/source/contract, response rationale,
all immutable events, manuscripts, and diffs are inspectable. “Assessed” means
an imported editorial assessment exists; it is not a passing score or a completed
revision experiment. A human decision about an action does not accept prose.

## CLI and response packets

```
python -m hapa_wisdom_studio.critique_cli --db DB pin --project PROJECT \
  --cards current-cards.json --manuscript MANUSCRIPT.md --revision r0004 \
  --expected-sha256 BASELINE_HASH
python -m hapa_wisdom_studio.critique_cli --db DB import --project PROJECT \
  --file NAR.json --family NAR --run story-r0004-NAR \
  --actor-label 'Assistant-authored NAR critique (imported assessment)' --finalized
python -m hapa_wisdom_studio.critique_cli --db DB append --project PROJECT --packet responses.json
python -m hapa_wisdom_studio.critique_cli --db DB list --project PROJECT
python -m hapa_wisdom_studio.critique_cli --db DB show --project PROJECT --card NAR-001
python -m hapa_wisdom_studio.critique_cli --db DB replay --project PROJECT
```

Place `--dry-run` before the subcommand to use a consistent temporary SQLite
backup; the owner database remains untouched. Native project creation stays with
`StoryStudio.create_project` / the existing project API. Pin/import/append never
make a new project silently. Finalized family imports require exact family
coverage, source revisions/contracts and baseline hashes. Unknown wrappers fail
closed. Adapters retain the original public record and map named fields to the
five artifacts without altering critic scores or abstentions.
The exact public Card assessment is retained. Wrapper receipts retain the source
file hash and original wrapper digest with editorial binding metadata; internal
assignment notes and coordination labels are not imported as product content.

A machine-authored response packet is one command or an array of commands:

```json
{
  "schemaVersion": "hapa.critique-journal-command.v1",
  "kind": "response-added",
  "idempotencyKey": "author-response-r0004-nar-001",
  "data": {
    "findingEventId": "ACTUAL_FINDING_EVENT_ID",
    "summary": "Describe the actual author response or planned action.",
    "rationale": "Explain the user-facing evidence and decision rationale.",
    "supersedesEventId": null
  }
}
```

Corrections use a fresh key and explicit supersession link. A new manuscript pin
can accompany a revision packet; its stable event ID is `critique-` plus the first
32 hex characters of SHA-256 over canonical JSON `{key: idempotencyKey, project:
projectId}`. Revision passage offsets use Unicode code points in the exact
snapshot. Reassess only an actual changed draft; success criteria are prospective
until genuine evidence and sentinel checks are supplied.

## Installation and verification

The bounded installer stages the existing installed package/web without replacing
its release lineage. Installation copies two new owner modules, UI assets, and
exactly matched server/index insertions. Every replaced file is backed up, and
replacement is atomic. The installer does not start a daemon, alter tokens or
security settings, or invoke a provider. Source and runtime updates remain local.

Before live migration, take a consistent SQLite backup and verify integrity and
foreign keys. Test on that copy, compare every preexisting Card/manuscript/review
table, then append through the owner writer. A migration never rewrites the
source catalog or critic files.

Fixture tests cover immutability, exact dedupe/conflict, rollback/restart,
replay, scope/source mismatches, correction and reassessment supersession,
linked manuscript diffs, bearer versus browser human authority, CSRF rejection,
manual-response persistence, and dry-run isolation. Native separate-tab QA checks
160-card coverage, source/vector inspection, deep-link reload and saved response.

## Manuscript entry and original/current evidence

The default entry for a project with an intended reading target opens its chapter
text without selecting a Card. Review controls and source machinery remain
secondary, and the sidebar distinguishes readable immutable journal snapshots
from native manuscript records. A legacy `#critique/{project}/{card}/{finding}`
link preserves its selected finding while opening the intended reading manuscript
with a labeled source-context panel. `#journal/...` retains explicit access to
the full journal record.

Authenticated GET `/reader/comparisons/{findingEventId}` is a replayable read
model only. It walks assessment supersession to the original critique, labels
the selected assessment's actual manuscript, and returns exact original quotes,
unique source locations and surrounding context. Only a unique unchanged exact
quote in the current reading target is labeled a direct retained match. Existing
revision-linked passage pairs remain related current context with replacement
alignment explicitly unclaimed. Missing or ambiguous quote locations never gain
fabricated links. No durable event, native manuscript, acceptance or word count
changes when this projection is read.

An optional eighth hash field identifies `initial-reviews`, `reassessments`,
`proposals` or an explicitly opened `wisdom` panel. Timeline entries therefore
open distinct original-draft, initial-assessment, rewritten-draft, reassessment
and unapplied-proposal destinations. Earlier deep links remain readable. These
are local display states, not approvals or new draft selections.

The comparison projection also supports authenticated GET
`/reader/{manuscriptEventId}/comparisons/{findingEventId}`. A Card panel uses its
actual reassessed manuscript as the comparison basis even when a newer partial
preview is the reading target. Uniquely located quotations from a linked
descendant reassessment supply attributed related passages; they never assert
an original-to-replacement equivalence. Missing or ambiguous current quotations
remain unlocated. NAR001's whole-book revision now exposes its five exact current
contexts while retaining all seven original quotations and the original judgment.

A frozen partial narrative preview uses existing `manuscript-pinned` and
`reading-target-selected` events, with no schema migration. A typed public
`hapa.narrative-preview-reading-target.v1` rationale receipt records the provided
source manifest, partial status, literal sample chapter numbers, verified source
notes and hashes, and the prior complete reading target. The read model recovers
these notes from immutable events. It labels the preview as work in progress,
keeps the prior complete draft available, and counts only assessments bound to
the exact preview pin. Numbered chapter links preserve nonconsecutive sample
numbers. Source-note links reopen the verified notes beside the corresponding
sample; neither the selection nor its notes imply acceptance or completed review.

`viewedManuscript` describes the selected snapshot independently of
`readingTarget`. Its word count comes from that exact pin's recorded reading
selection when available, including superseded selections. Otherwise the read
model calculates and labels the legacy whitespace count of chapters before
Source notes, including headings/citations and excluding front matter/notes.
The prominent viewed-draft counts and sidebar describe the displayed version.
When the intended target differs, its counts appear in a separate explicitly
labeled target line and return control. Reading a historical version changes no
durable records or reading intention.

A full narrative reading selection uses the existing target/pin contracts and
the additive `source-document-pinned` kind in the same immutable journal table;
there is no SQL migration. Its `source-notes-and-author-readthrough` role retains
the exact25 sidecars, public author continuity reading and delivery receipts in
a digest-bound `hapa.narrative-companion-bundle.v1` document. This avoids the
20,000-character rationale limit without misclassifying notes as responses or
assessments. `hapa.narrative-draft-reading-target.v1` links the bundle, complete
section order, attributed word count and historical target references. Notes
and the author reading replay beside their actual narrative snapshot. The author
reading is labeled separately from independent Card review and human acceptance.

Numbered headings accept middle-dot separators; registered interludes receive
stable suffix IDs in manuscript order, such as `chapter-20a`. Chapter and interlude
counts remain separate. Exact section slices partition the entire pinned text.
Historical preview/rewrite/source-assessment records retain their own counts and
review bindings. Independent new-candidate judgments may use `assessment-imported`
without response/revision/supersession links, retaining prior-review references
inside their exact public source records; they never imply applied revisions.
Current-candidate Card coverage counts only distinct Cards assessed for that pin.

Finalized independent candidate imports retain the complete original UTF-8 JSON
packet and optional companion Markdown report as `source-document-pinned`
events, with roles `critique-packet` and `critique-report`. Their exact hashes and
event IDs appear in each assessment's source receipt. The canonical writer
checks the packet's manuscript/source binding and that the exact public record
occurs once in the packet. Prior-review IDs resolve from the supplied file,
record and manuscript hashes to actual historical judgments of the same Card;
they are references rather than supersession or revision links. Dedupe and replay
include these source-document references. This adds no SQL schema or accepted
manuscript mutation.

The reader's `independent-new-candidate` comparison mode presents the selected
judgment's exact assessed manuscript, evidence locations and prior-review links.
It does not infer retained passages, replacement alignment, measured gains or
human acceptance across different editorial scopes. Source-bound Unicode offsets
can locate repeated quotations when the exact slice and supplied hashes agree.
Invalid coordinates or ambiguous quotations without coordinates remain unlocated.
The UI can lazily retrieve the complete immutable JSON packet and public report
through authenticated journal event GETs. Current-version coverage and outstanding
responses are separate from historical totals; responses and explicit human
accept/reject/defer decisions still use the canonical append writer.

A finalized machine author-response delivery uses the `editorial-response-bundle`
role on the same source-document kind. `hapa.editorial-response-bundle.v1` retains
exact public JSON/Markdown documents, per-document hashes and manuscript binding.
Build scripts can remain source-file hash references rather than UI content.
The summary and consolidated proposal remain source documents with unperformed
edits; importing them creates no applied revision, reassessment or human decision.

Each individual `response-added` event carries a typed public
`hapa.editorial-author-response-receipt.v1` rationale. The canonical writer checks
its exact source record/digest, actual finding, Card/contract pins, manuscript,
disposition, substantive rationale and unexecuted/unaccepted status. The source
bundle participates in replay lineage. Machine response receipts cannot be
attributed to the authenticated human operator or used as human decision events.
Null registration IDs in original source documents remain unchanged; returned
journal response IDs are separate canonical receipts.

The reader exposes saved machine responses beside their exact current critiques,
with the readable summary/proposal and immutable full source bundle. Registered
response counts derive from events, separately from source-document record counts.
Missing responses, missing human decisions and outstanding findings are distinct
current-version measures. A response alone does not close a finding: a finding
remains outstanding when either its response or its explicit human decision is
missing, matching the existing canonical journal projection. Human action
decisions still do not accept manuscript prose or record literary test results.
