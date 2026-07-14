# Semantic Review Workbench

The Semantic Review Workbench is the human authority boundary between semantic
candidate generation and durable Story World or manuscript changes. It presents
one recoverable queue over four immutable source families:

- Story Object revisions, including character, scene, plot-point, timeline, and
  any additional project-owned Story Object types;
- shared semantic assertion revisions, including claims, relationships, and
  Card answers;
- provider-backed semantic-distillation candidates, including entity,
  relationship, causal, chronology, reader-effect, and world-system findings;
- review-derived candidates created by an earlier correction, merge, split, or
  supersession.

The queue does not imply that candidates from these sources have equal truth or
authority. Every item retains its source kind, truth label, confidence, exact
candidate revision digest, source-anchor digests, manuscript version/digest,
and hierarchy binding when one exists. Older manuscript versions and weak
legacy bindings remain visible rather than being silently upgraded.

## Human operations

One closed `hapa.semantic-review-command.v1` request can append explicitly
enumerated operations:

- `accept` retains one source as `accepted-non-canon`;
- `reject` marks one source rejected without deleting it;
- `correct` adds one review-only descendant of one source;
- `merge` adds one review-only descendant of two or more same-class sources;
- `split` adds two or more review-only descendants of one source;
- `supersede` adds one review-only successor while preserving the superseded
  source.

Accept and reject produce no derived candidate. The other four operations must
name every output, and every output may reuse only source-anchor digests already
present on its inputs. A derived candidate cannot cross candidate classes or
combine different manuscript versions. Card-answer descendants must bind a
real Card and Card revision. The service, not the client, resolves and embeds
the complete immutable source-candidate snapshots.

Every command supplies the expected global review tail. The store appends one
hash-linked `hapa.semantic-review-record.v1` and a body-light event. A stale
tail, unknown revision, mismatched digest, fabricated evidence digest,
non-human actor, cross-project source, reused derived revision ID, or invalid
operation cardinality fails before any write. Repeating the identical review
ID, command, project, and actor is idempotent; changing any of them is an
idempotency conflict.

## Projection and recovery

`hapa.semantic-review-projection.v1` rebuilds the queue from immutable source
tables and the complete review chain. It includes current disposition and the
entire decision history for every candidate. Rejected, corrected, merged,
split, superseded, and later reconsidered revisions therefore remain
recoverable. Facets cover candidate class, every observed Story Object type,
every observed relationship type, review status, and source family.

Replay and project recovery are read-only. They recompute source digests,
record digests, parent links, resolved source snapshots, derived candidates,
and the final projection digest. The storage table has update/delete rejection
triggers. Rebuilding the projection never writes a repair, changes a current
Story Object pointer, advances a semantic assertion, updates a Card answer,
moves the accepted manuscript head, or promotes canon.

## Shared interface contract

The browser queue, authenticated review API, and JSON CLI all use the same
command document. Interface adapters may select candidates and help assemble a
request, but they do not have separate decision semantics. The authenticated
human actor is injected at the interface boundary rather than accepted as a
request field. Keyboard actions in the browser stage the same explicit
operation as pointer actions and require a final append action; focus and queue
selection remain visible after a projection refresh.

Portable schemas:

- `schemas/semantic-review-command.schema.json`
- `schemas/semantic-review-record.schema.json`
- `schemas/semantic-review-projection.schema.json`
- `schemas/semantic-review-recovery.schema.json`

## Authority statement

Semantic review is proposal-only. `accepted-non-canon` means the human retained
a candidate for later work; it does not mean the statement is a canon fact or
that prose should change. Corrections, merges, splits, and supersessions are
new review candidates, not Story Object revisions. Any later Story World,
Card-answer, canon, or manuscript mutation must pass its own separately
authorized append boundary.
