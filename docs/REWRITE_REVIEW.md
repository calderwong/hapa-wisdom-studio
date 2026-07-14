# Trusted Rewrite Review aggregate

`RewriteReviewService` assembles one deterministic, read-only review document for an
immutable Rewrite Variant revision. It is the server-side truth source for reviewing a
candidate; it is not a merge command, a semantic certification, or a durable projection.

The returned contract is `hapa.rewrite-review-aggregate.v1`, defined by
`schemas/rewrite-review-aggregate.schema.json`. The service never appends an event, writes
a review row, invokes a provider or Avatar, changes accepted prose, creates a manuscript
version, mutates Story state or canon, or records Card Experience. `projectionDigest`
seals the assembled response so API, CLI, and UI consumers can compare the same snapshot.

## Joined evidence

Every required link is replayed before it is exposed:

| Review section | Trusted source and check |
| --- | --- |
| Selected rewrite | Full Rewrite Variant root and append-only revision replay; the selected revision defaults to the current tail and may be selected explicitly by ID. |
| Prose diff | Exact BranchDiff replay, exact revision candidate binding, artifact read, and unified-diff digest check. |
| Current eligibility | The same BranchDiff acceptance gate used by the accepted-head decision path, after a direct accepted-head comparison. The result is advisory only; an authenticated human decision remains separate and mandatory. |
| Continuity Sentinel | Latest Sentinel replay for the source Writer variant. A missing run is represented as `not-run` and `unknown-not-assessed`, and blocks the acceptance gate. A missing or invalid record once linked is an integrity error. |
| Semantic impact | A fresh, in-memory Patch Preview impact snapshot for the selected candidate plus replay of the source Patch Preview. It does not append a Patch Preview revision. |
| Supersession | Projection over every immutable rewrite revision. Rollbacks preserve the earlier candidate origin, so rollback-to-provider and rollback-to-edit attribution remain distinct. |
| Story Objects | Current declared and dependency-derived Story Objects from the trusted impact graph, including explicit evidence class and truth status. |
| Writer, Cards, provider | Writer generation replay; exact Writer variant, request, provider invocation, accepted transaction, Card run, evidence and counterevidence digests; provider and requester-editor attribution are kept separate. |
| Mode | Exact Mode command, result, receipt seal, Rewrite binding, accepted-base binding, and Tool Authority request-binding digest. An unrouted generation is explicit and has no invented receipt. |
| Tool Authority | Full replay of the Mode, BranchDiff, Rewrite proposal, and accepted-head decision audits. Resource, subject, operation, expected state, policy, target digest, and request-binding digest must all match. |

Required evidence is never inferred from nearby rows. Missing, tampered, or ambiguous
Rewrite, Writer, BranchDiff, Patch Preview, Card, Mode, Story Object, or Tool Authority
lineage raises `RewriteReviewError` with `rewrite_review_lineage_invalid` or
`rewrite_review_lineage_ambiguous`. Unknown assessment state remains data rather than being
silently upgraded:

- no Sentinel becomes `continuitySentinel.state = "not-run"` and a blocked gate;
- semantic certification and candidate continuity validation remain `not-performed`;
- unavailable semantic-model coverage remains named in `semanticImpact.unknowns`;
- a source Patch Preview that predates an edit is retained but marked as not applying to
  the selected candidate;
- no human decision becomes `acceptedHeadDecision.state = "not-requested"`.

## In-process use

All stores must share the exact `Database` instance. They should be the already-initialized
application stores, rather than a parallel connection:

```python
review = RewriteReviewService(
    rewrite_store,
    continuity_sentinel_store,
    preview_store=rewrite_store.writer.previews,
    branch_store=rewrite_store.branches,
    writer_store=rewrite_store.writer,
    authority_store=rewrite_store.tool_authority,
)

current = review.get(project_id, rewrite_variant_id)
historical = review.get(project_id, rewrite_variant_id, revision_id=revision_id)
```

The default is the current rewrite revision. Historical selection changes only which
immutable candidate is reviewed; `selectedRevisionIsCurrent`, the supersession projection,
and the current accepted-head comparison remain explicit.

## API, CLI, and UI parity

All public surfaces consume the same `RewriteReviewService` result; none recomputes
eligibility or joins provenance independently.

| Surface | Contract |
| --- | --- |
| Authenticated API | `GET /v1/projects/{projectId}/rewrite-variants/{rewriteVariantId}/review` with one optional, non-repeated `revisionId` query parameter. The request body must be empty. Unsupported, repeated, blank, malformed, cross-project, or integrity-invalid reads retain stable `RewriteReviewError` documents. |
| JSON CLI | `rewrite-variant review PROJECT_ID REWRITE_VARIANT_ID [--revision REVISION_ID]`. It builds the same store graph and returns the aggregate unchanged. |
| Changes workbench | Fetches the review together with the selected Rewrite detail and renders only server-owned prose diff, eligibility, Sentinel state/applicability, semantic impact and unknowns, affected Story Objects, supersession, Writer/Card/Mode/provider provenance, and Tool Authority decision state. |

The API and CLI each construct one coherent store graph on their request's exact `Database`
instance. Within that graph, Rewrite, artifacts, branches, Writer, Patch Preview, Sentinel,
and Tool Authority custody share the same dependency objects; no second database connection
or independently joined review path is introduced. Cross-project identities return not
found; missing, tampered, and ambiguous linked evidence fails closed. The browser uses the
same stale-request and project tokens as the Rewrite detail, clears stale review state on
errors or project changes, and does not derive an eligibility badge from local revision or
Sentinel fields.

There is deliberately no POST, PATCH, DELETE, merge, apply, accept, or eligibility-override
surface for joined review. Accepted-head decisions remain exclusively on the authenticated
revision-control decision route.

The node manifest publishes `rewriteVariantReview`,
`rewriteReviewAggregateSchema`, and the matching read-only/parity capabilities. Desktop
release packaging includes all validated schema files and the review service automatically.

## Verification focus

`tests/test_rewrite_review.py` covers passing and absent Sentinel state, current edits,
rollback-to-provider supersession, provider/requester attribution, bound and unbound Mode,
human rejection, exact Tool Authority request bindings, deterministic projection digests,
schema closure, missing/tampered/ambiguous evidence, and an all-table/accepted-head/SQLite
change-count assertion proving each aggregate read performs zero durable writes.
Surface tests additionally cover authentication, the closed query, current/historical
API–CLI equality, project scope, stable integrity errors, browser rendering boundaries,
packaged schema presence, and the absence of any review-time accepted-head mutation.
