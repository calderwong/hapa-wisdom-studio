# Post-generation Continuity Sentinel

The Continuity Sentinel is the mandatory post-generation reasoning gate for a
Hapa Writer variant. It does not rewrite prose or update story state. It records
one explicit proposal snapshot describing what the exact candidate would change,
what remains unknown, what conflicts, how effects propagate, and whether the
candidate may proceed to a separate human merge review.

This plane is distinct from the accepted-head Continuity Engine. The Continuity
Engine models baseline state from semantic, temporal, knowledge, and world
candidates. The Sentinel compares one exact generated Writer branch to its exact
accepted base and asks for explicit candidate-state propagation before that
branch can be accepted.

## Exact input lineage

`ContinuitySentinelStore.template()` fails closed unless it can replay and bind:

1. one sealed `hapa.writer-generation-variant.v1` record and digest;
2. its exact Writer generation record;
3. the exact inert branch and BranchDiff, including target snapshot digest;
4. the exact Patch Preview proposal revision and digest;
5. the accepted Revision Transaction, accepted proposal, and transaction digest;
6. the accepted base manuscript version and content digest;
7. every selected Card's Card ID, Card revision, role, protocol-run ID, and
   sealed record digest;
8. the current Project Constitution snapshot and digest; and
9. every exact Writer operation ID.

New revisions require the Writer base to remain the current accepted head and
the constitution digest to match the template. A moved head or amended
constitution makes new assessment writes stale. Historical revisions retain
their bound constitution snapshot, remain readable, and replay against their
original immutable lineage.

## Eleven required domains

Every append contains exactly one assessment, in canonical order, for each of:

- `character`
- `relationship`
- `world`
- `timeline`
- `inventory`
- `injury`
- `ability`
- `knowledge`
- `promise-open-loop`
- `causality`
- `canon-constraint`

Nothing defaults to passing. Every assessment has exact evidence references,
explicit Writer operation references, a rationale, and one of:

- `no-change-observed`
- `candidate-change`
- `unknown`
- `conflict`

All Writer operations must appear in at least one domain assessment. Every
detailed change, unknown, and conflict must appear in exactly its domain's
assessment. This prevents a nominal eleven-row checklist from omitting the
actual generated edits.

## Closed candidate-state records

Candidate changes use typed state values only: text, number, boolean,
reference, reference set, status, unknown, or absent. Each change binds:

- a stable change ID, domain, state key, and subject IDs;
- add/remove/modify/transfer/open/resolve/break/reveal/conceal/cause/prevent/
  preserve semantics;
- explicit, inferred, or unknown intentionality;
- typed before and after values;
- exact base/candidate evidence;
- exact Writer operation IDs;
- dependent state keys, confidence, and rationale.

Unknowns and conflicts are separate first-class records. They cannot be hidden
inside prose notes. Unknowns carry severity and a concrete question. Conflicts
carry severity, a closed conflict class, exact evidence, and a remediation.

Propagation edges connect declared state keys through closed relations such as
causes, requires, enables, disables, reveals, opens, resolves, constrains, or
conflicts-with. Dependent state keys that have no explicit edge remain visible
as orphan propagation and block eligibility.

## Exact evidence and canon coverage

Evidence anchors name either `accepted-base` or `writer-variant`, use Unicode
code-point offsets, include exact text and its SHA-256 digest, and declare a
closed evidence role. Trusted code slices the bound artifact and rejects an
offset, text, or digest mismatch before any write.

Every referenced Writer operation must also have cited evidence on both sides:
an accepted-base anchor overlapping its exact permitted range and a
Writer-variant anchor overlapping its exact result range. The UI creates those
paired anchors for every operation, including zero-width insertion points; it
does not silently reason from only the first operation in a multi-edit variant.

The template derives mandatory canon checks from every Revision Transaction
protected invariant and every non-empty current constitution canon, voice/style,
representation/ethical, and format/length constraint. An assessment must return
those constraints once, in order, with the exact statement, criticality,
authority record, and authority digest. Each status is explicitly preserved,
violated, or unknown.

## Independent threshold verdict

The producer does not submit a pass/fail flag or threshold values. Trusted host
code computes the v1 policy:

| Defect class | Maximum |
| --- | ---: |
| Critical conflicts | 0 |
| Critical unknowns | 0 |
| Critical canon exceptions | 0 |
| High conflicts | 0 |
| High unknowns | 0 |
| Unresolved canon checks | 0 |
| Orphan propagation dependencies | 0 |

The result is either `blocked-by-continuity-sentinel` or
`eligible-for-separate-human-merge-review`. A passing record is not a literary
or continuity proof and does not accept anything. It means only that the
explicit assessment did not exceed the fixed thresholds.

## Merge enforcement

Generated Writer BranchDiffs cannot be accepted without the latest matching
Sentinel revision. `BranchDiffStore.decide_head()` verifies the latest record's
seal, exact Writer variant and diff, accepted base, current constitution, and
trusted eligibility result. A SQLite trigger supplies a second acceptance
backstop once the Sentinel store is installed. Manual BranchDiffs are unchanged.

The same decision gate inspects sealed rewrite-revision custody and exact
partial-merge projection digests before classifying a proposal as manual.
WIS142 edit diffs and rollback-to-edit diffs are ineligible, and WIS074-derived
diffs remain blocked until an explicit reviewed Writer adapter exists. The
accepted decision retains its Tool Authority record binding, and the head
lineage event records that audit-record ID directly.

The Sentinel itself has no accepted-head mutation path. Even a passing record
still requires a fresh, authenticated human `revision-head` decision.

Partial-merge materialization has an additional custody boundary. The source
Writer Sentinel remains provenance only: once the selected subset is
materialized, `PartialMergeAcceptanceStore` requires a new append-only Sentinel
assessment bound to that exact derived BranchDiff, target digest, accepted
operation set, accepted base, and constitution snapshot. A current passing tail
enables only the separately sealed human accepted-head decision; it does not
inherit or relabel the source Writer pass.

## Append-only storage and recovery

Sentinel identity is unique per project and Writer variant. Revisions are full
immutable snapshots with:

- monotonically increasing revision number;
- exact parent revision ID and digest;
- request and idempotency identities;
- sealed command and record digests;
- complete source binding, analysis, and host-computed verdict;
- an append-only, body-free lineage event.

Database triggers reject update and delete. Lists and events omit manuscript
quotes and full analysis bodies. `replay` validates the complete parent chain,
command and record seals, source artifacts, Card records, evidence anchors,
canon coverage, propagation, and recomputed verdict. `recover` is a read-only
project audit.

## UI, API, and CLI

The Changes view provides a non-technical workbench. It selects an exact Writer
variant, displays all lineage bindings and Card runs, requires a conclusion and
rationale for all eleven domains, captures typed candidate changes/unknowns/
conflicts and dependencies, requires every canon finding, appends a full
revision, and shows the independent verdict and immutable history.

Authenticated API:

- `GET /v1/projects/{id}/continuity-sentinel-template?writerVariantId=...`
- `GET|POST /v1/projects/{id}/continuity-sentinels`
- `GET /v1/projects/{id}/continuity-sentinels/{sentinelId}?revisionId=...`
- `GET /v1/projects/{id}/continuity-sentinels/{sentinelId}/replay`
- `GET /v1/projects/{id}/continuity-sentinels/recover`

JSON CLI:

```text
continuity-sentinel template PROJECT WRITER_VARIANT
continuity-sentinel append PROJECT COMMAND_JSON_OR_PATH
continuity-sentinel list PROJECT
continuity-sentinel show PROJECT SENTINEL [--revision REVISION]
continuity-sentinel replay PROJECT SENTINEL
continuity-sentinel recover PROJECT
```

The command, revision, replay, and recovery contracts are in
`schemas/continuity-sentinel-*.schema.json` and are closed to unsupported
fields.

## Authority and Avatar participation truth

Sentinel authority is proposal-only. It cannot merge, apply, mutate the
accepted head, update Story Objects or other story state, promote canon, append
Card Experience, dispatch external work, invoke a provider, or invoke an
Avatar. The reasoning actor is recorded as a human or agent requester;
`providerInference` is `not-asserted` and `avatarParticipation` is
`not-invoked`. Typed actor labels cannot manufacture execution provenance.
