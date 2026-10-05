# Keep story knowledge current while writing

Owner: Hapa Wisdom Studio / Story Foundry. Version 1, October 5, 2026. Local prototype; source-built capabilities and remaining work are listed below. Runtime installation is a separate verified receipt.

## Purpose and existing owners

When a writer uses a character sheet, event ledger, Wiki page, plot plan, item, place, relationship or knowledge state to continue writing, changes made by the new prose must return to those records before subsequent writing relies on them. Do this at a meaningful scene or chapter boundary. A working paragraph or keystroke does not need its own transaction.

This extends [Story continuity](STORY_CONTINUITY.md), [Story Foundry](STORY_FOUNDRY.md) and the Writer’s Room Echo-grounded authoring protocol. It follows Hapa Shared Grounding, Prototype Lifecycle and Second Brain Continuity: preserve source evidence, append corrections, use native owners, verify readback, and sharpen the working route after actual use. It adds no parallel manuscript store, autonomous writer, indexing daemon or canon authority.

Wisdom Studio owns Foundry prose, event/state declarations, working Wiki records and discussion. Writer’s Room owns its plot presentation and explicit snapshots. Builder owns native Avatar IDs, Mind, media and Echo. Second Brain owns private discovery, revisioned shared character text and actual agent memory. Worldbuilding Wiki owns reviewed canon. Storage in any one of these does not transfer another owner’s authority.

## Keep acceptance states separate

These are independent facts, not a single success flag:

| State | Meaning |
| --- | --- |
| Proposed | An attributed interpretation or intended change awaits a decision; it is not applied state. |
| Structurally validated | References, hashes, scope and declared preconditions pass; completeness and literary truth are not proven. |
| Recorded for this draft | A bounded author decision permits this exact provisional state in the named editorial edition/branch. It is visibly provisional and cannot leak into another branch. |
| Reviewed shared state | The appropriate owner has accepted the identified proposal into the specified shared scope. |
| Approved canon | A separately authorized human decision promotes identified claims through the Wiki owner. |

The existing Foundry `reviewed` status is an authored workflow label. It must not stand in for the decision receipt above. Machine authors must never create human answers or approval receipts. Prepared, delivered, read, recorded and approved are separate receipts.

An unresolved proposal can be stored without blocking unrelated work. It blocks a subsequent scene only when that scene relies on its unsettled result. A writer may explicitly choose a provisional alternative within the current editorial brief and record that choice; this does not resolve a contested canon question. If the selected edition permits proposal storage only, its joined packet must not apply the proposal automatically.

## The scene transaction

1. **Read the current basis.** Select project, edition, editorial branch and the next scene. Read current human discussion, last coherent checkpoint, plan and relevant source records. Retrieve entry character states, local place/item state and definitions actually needed. Pin record IDs/revisions/digests, owner event tail, applicable reader/subjective cut, knowledge permissions and source timestamps. A stale search hit routes to the current owner; it is not a replacement for that read.
2. **Draft within that basis.** Preserve the requested prose and existing protected qualities. Maintain a small reliance list as consequential constructions are used or introduced. Writing may remain exploratory; missing clock precision is an explicit unknown rather than an invented number.
3. **Record the meaningful change set.** At the scene boundary, prepare the prose revision plus introduced/used definitions, event coordinates, before/after changes, supporting Wiki/plot updates, uncertainty and contradictions. Each change links the exact source chapter revision/content hash and passage locator or excerpt, the old record/digest or explicit absence, the affected entity/scope, reason, actor and decision status. Do not cite a generated summary as independent evidence for its own fiction.
4. **Review coverage and contradictions.** Declare what was examined, what was unchanged, what was updated and what remains pending. Include the source ranges covered; missing coverage is visible. Deterministic checks can verify supplied references, causal cycles, state preconditions and stale dependencies. A named reviewer remains responsible for whether consequential facts were omitted or misread. A quiet scene may explicitly declare no consequential state change.
5. **Append through the owner.** Submit a coherent Foundry command batch using the existing atomic writer, exact expected record digests and stable idempotency keys. Within that batch, order commands so intermediate validation has its required definitions, or use one package containing the complete mutually dependent change set. Preserve prior manuscripts and human edits. Never mark a checkpoint ready merely because its prose was saved.
6. **Read back and continue.** Verify the owner receipt, exact stored chapter and record digests, replayed state, omissions and pending projections. Build the next author packet from that committed basis. Store the packet’s input digest and returned checkpoint/sequence in the next scene’s reliance list. No writer may claim to have used updated state while using an earlier packet silently.

The minimum per-scene record therefore binds: a unique transaction identity; project/edition/branch; entry checkpoint and relied-on revisions; chapter/scene and exact prose digest; declared introduced/used/changed entities; event/delta/evidence references; no-change or pending dispositions; attributable review; unresolved contradictions; owner save/readback; and next-packet freshness. Reuse the existing scene-checkpoint and ordinary Foundry record envelope. Newly validated fields belong in its versioned owner schema; do not hide a gate inside an unvalidated note.

## What must be recorded

| Construction relied on | Required change evidence |
| --- | --- |
| Character, Soul, branch-self, body or copy | Exact local portrayal ID and explicit identity relation; native Avatar link only with verified Builder ID and appropriate scope. Same name, color or Soul is insufficient. |
| Scene, event or plot | Causal parents, local clock uncertainty, subjective sequences, reader position and editorial revision remain separate. Track plan as planned, fulfilled, changed, deferred or contradicted with evidence. A reveal reorder does not create a world fork. |
| Character knowledge, belief or memory | What was experienced/learned, by whom, through which access path and at what experience cut; belief/certainty and actual author truth remain distinct. A narrator sentence does not teach every character. |
| Relationship, promise or allegiance | Directed participants, prior/new status, scope and evidence; mutuality must be demonstrated or explicitly proposed. |
| Item/resource | Stable item identity, holder/custodian, physical location, quantity, state/condition and transfer event. Record removal from the old holder and addition to the new holder coherently. Unknown location is not possession. Copies require explicit separate identity/lineage. |
| Place, mechanic, skill, faction or consequential name | Versioned definition, limits/costs, current local state and relevant demonstrations. Do not infer XP, level, healing or replenishment from silence. |
| Condition or temporary constraint | Entry evidence and exit/superseding event. Close each restriction’s applicability at its evidenced transition; preserve its earlier truth. A new positive state does not automatically close another condition. |
| Source, song or reference | Source owner, exact ID/revision/digest and inspected passage. Echo inspiration or pinned lyrics do not automatically become fictional character knowledge. |

Current character-state replay is not a general item/place state engine. Until typed non-character state is implemented, record item/place changes as source-linked typed Wiki/event proposals and flag them in the packet as declared, not mechanically replayed. Do not pretend an item is a character to pass a validator.

## Cross-book continuity and revisions

A continuing self entering the next book uses an exact predecessor cut: source project/edition, immutable sequence/tail, character ID, final event or subjective/reader cut, state digest and the field-by-field carry/exclude rationale. Preserve the destination’s entry disclosure boundary. An opaque source file copied into Book 2 does not establish inherited state.

Same-self continuation and fictional fork are different operations. The existing `forkOf` rule only inherits its supported epistemic fields from a same-edition parent experience cut. It must not be repurposed to copy a whole cross-book inventory, body or relationships. A supported cross-book baseline records explicit lineage and named domain decisions. Unknown or contested mappings remain proposals; no display-name join is permitted.

When new evidence changes a record, append a new revision and supersession relation. Retain old/new evidence and any disagreement. Calculate the affected dependency set and mark downstream packets/checkpoints stale; do not rewrite downstream prose automatically. A removed scene or retracted claim produces an explicit supersession/retraction disposition. Absence from a later package is not deletion. Historical editions remain readable at their original owner sequence.

## Partial saves, recovery and continuation

Foundry’s existing `StoryFoundry.append` transaction provides all-or-nothing custody for one owner. Cross-owner delivery cannot be described as one atomic transaction. Record a durable intended delivery before invoking another owner, with destination scope, source digest, operation ID and status. Use the existing owner’s operation receipt and append acknowledgement or failure after readback. A pending index or shared-layer update must remain `index_pending` or `delivery_pending`, with the failed boundary and retry instruction visible.

If the writer stops before Foundry commit, retain the private draft and prepared package with their basis; no saved claim is made. After an ambiguous result, reconcile by original operation identity and immutable history before retrying the exact same request. Changed bytes require a new operation. Stale expected digests require a fresh owner read and three-way integration; a current digest alone is not permission to overwrite a human change.

Continue only when the relied-on knowledge is present in the committed branch state and the next packet names that revision. A missing fact, unresolved relied-on contradiction, invalid precondition or unrecorded dependency blocks dependent continuation. Explicit degraded operation may support unrelated exploratory prose using a pinned last coherent basis, visible missing facts and a prohibition on presenting it as a ready successor. A missing search projection alone need not block local writing if verified owner records are available; an unavailable sole state owner does.

Durable delivery receipts support finite recovery during the authorized task. No new background worker or schedule is implied. A successful retry must not duplicate XP, items, events, character revisions or accepted decisions.

## Shared writeback, retrieval and learning

Branch working knowledge can feed later prose immediately after its authorized branch decision and owner readback. Shared character changes and reviewed Wiki proposals are separate delivery steps with exact source lineage. Use permitted project/branch character scopes where available. If the installed grant only permits global scope, do not broaden the grant or pour provisional branch facts into global Canon/Memory; preserve the proposal and report the unavailable route.

Private discovery indexes point to the exact edition, chapter and supporting record revision, with indexed/source digests and freshness. Approved documentation changes use the existing scoped protocol catalog: dry-run the named manifest, apply once, check and read back the exact article. Use a finite, explicitly enumerated document set within the owner’s per-transaction limits; record every batch and expose partial delivery. This authorizes neither unbounded ingestion nor a whole-corpus rebuild. Keep private manuscript bodies out of public repositories and canon pages.

An author packet joins exact chapter excerpts, entry state, selected Wiki/plot/item/place records, evidence and unresolved proposals. It reports total/included/omitted counts and why; a byte budget cannot silently discard a relied-on fact. A restricted actor/audience packet is separately generated under its own knowledge/disclosure cuts in a fresh suitable context. General author or actual-agent memory must not leak into that packet.

At a meaningful completed writing batch, append a concise attributed lesson to the actual participating specialist’s permitted namespace: intention, useful evidence, decision, result, unresolved question and source receipt. This is work memory, not a fictional character memory. If `/api/context` supplied a real sharpening run, close that run through its feedback route; a read-only context pack creates no such run. Do not fabricate learning, participation or feedback IDs.

## Verification and adoption

This protocol becomes executable only where the owner exposes and tests its declared gates. Keep the installed matrix beside it: schema validation, dependency/coverage gate, replay, proposal decisions, next-packet retrieval, UI/API/CLI parity, cross-owner delivery, item/place state and recovery. Planned rows stay planned.

Adoption is prospective and explicit per edition/pass. Preserve the two original completed book snapshots and their completion receipts. Repairs append source-linked proposals and reviewed corrections; legacy scenes are not silently opted into a new gate. At book close, retain the existing exact-book/series 160-Card review and completion rules. Neither completeness of a template nor a passing hash check proves literary review or canon approval.


## Version 1 executable surface and limits

Use `hapa.write-time-knowledge.v1` inside the existing Foundry `plan` record,
under `fields.writing`. `fields.kind` selects `writing-policy`,
`writing-knowledge-proposal` or `writing-transaction`. The portable schema is
`schemas/write-time-knowledge.schema.json`; `story_writing.py` is the canonical
runtime validator and packet compiler. Generic import/revision routes enforce
it inside the existing append transaction; no second ledger is introduced.

| Capability | Version 1 boundary |
| --- | --- |
| Prospective scene/chapter gate | Explicit policy pins all activation chapter digests. A later changed chapter must arrive in one package with exact scene checkpoints, input pins, change pins, coverage, review disposition and transaction status. Existing editions/history are not backfilled. |
| Coverage | Every domain is declared unchanged, recorded, proposed or unknown with a reason and named records where changed. Ready refuses unresolved coverage. A blocked transaction saves recovery work without claiming readiness. This is declaration validation, not prose extraction. |
| Proposal custody | Exact target revision, proposed record, source hashes/quotes and lineage are stored separately. Pending proposals do not change replay. Human authenticated acceptance must append the exact target revisions and proposal disposition together. Canon remains unchanged. |
| Dependency freshness | Input digests are checked before commit; current packets compare post-commit dependency pins, source proposal pins and scene evidence. Global critical proposals may conservatively block a branch; unrelated branches are separate scopes. |
| Author retrieval | `GET /v1/projects/PROJECT/story-foundry/continuity/writing-packet?editionId=EDITION&chapterId=CHAPTER` or `continuity-writing-packet --project PROJECT --edition EDITION --chapter-id CHAPTER`. Optional `recordIds`/`--record-ids` is a comma-separated explicit list; `branchId`/`--branch-id` defaults to `draft-main`. Existing as-of and reader coordinates are supported. |
| Human retrieval | A chapter's **Prepare writing context** button downloads the same source-linked author packet and displays pending/stale blockers. It preserves unsaved forms. This is author material; reader coordinates constrain state only, not the full author reference records. |
| Search | Continuity Wiki filtering includes full disclosure-safe page bodies as well as title/summary/type. Selected records and unsaved forms remain in place. |
| Cross-owner delivery | An optional transaction outbox records explicit pending owner/record IDs/idempotency keys. The explicit writing-commit route performs bounded post-commit delivery through the existing scoped owner catalog, preserving durable acknowledgements/failures and source freshness; see [delivery contract](WRITING_DISCOVERY_DELIVERY.md). Generic imports can leave an outbox pending; no daemon drains it. |
| Remaining work | Rich semantic decision UI, partial/provisional proposal acceptance, typed item/place replay and general local-clock querying remain pending. Writer desktop consumption is a separately verified client integration. There is no background outbox drainer. |

Packet output includes owner tail, record pins, packet digest, exact chapter and
linked records, state, relevant discussion, proposals, blockers, full included/
omitted counts and `prepared-not-delivered-or-read`. No default token cap silently
truncates a dependency. Do not pass this author packet to a restricted performer.
`legacyUnattested` explicitly identifies a chapter without a version-1 writing
transaction. A displayed `allowed` means no mechanically identified blocker in
the declared scope; it does not establish semantic completeness or human reading.

Safe migration: append policies and source-linked repair proposals, preserve the
old snapshot and current prose, review the semantic proposals, then begin the
next writing pass. Do not backdate or manufacture compliance receipts for the
first drafts. A pending same-self baseline is deliberately not `forkOf`.


## Temporal validity, not one timeless final state

An endpoint projection is only the state at that cut. Captivity, uncertainty, reunion and later knowledge can all be correct at different story times. A remove/set delta closes or changes applicability from its supported event onward; historical events and earlier-cut retrieval remain intact. Contradictions mean incompatible assertions that apply to the same entity, story interval, edition/branch and perspective. Mere chronological difference is not a contradiction. Narrator knowledge never automatically updates every participant.

Keep four selectors distinct: edition/editorial branch, saved editorial `asOfSequence`, reader book/chapter/scene, and a character’s subjective experience sequence. The current state endpoint supports the two latter cuts separately. Event coordinates retain local clock/frame labels and uncertainty, but arbitrary local-clock/world-time queries are not implemented. Do not turn chapter order into a universal clock or claim the branchId author-packet filter creates a separate state universe; state branches require their own edition/portrayal/event identity.

A transition known only between two scenes records the interval and unknown precise instant. “First verified at chapter 31” is not “certainly happened exactly at the chapter boundary.” A historical sent message is not a present physical resource; preserve the act and its source time without asserting current possession/access. A former unknown can remain a historical experience while later source-linked learning changes the current claim.

Interdependent pending proposals may declare `provenance.reviewGroupIds`. Human acceptance must append every exact proposal in that group and its combined target revisions atomically. Individual approval that would leave an unclosed interval or incompatible shared event target is rejected. Pending proposals never alter reader or subjective replay.
