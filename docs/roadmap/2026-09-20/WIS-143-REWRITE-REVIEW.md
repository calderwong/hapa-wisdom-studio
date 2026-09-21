# wis-143 — trusted rewrite review and exact decision routing

Date: 2026-09-20 PDT  
Truth class: verified implementation; automated integration evidence; live browser execution against an isolated eligible fixture  
Quality boundary: no genuine human literary judgment or prose-quality improvement is claimed.

## Result

The existing rewrite, partial-merge, Continuity Sentinel, and accepted-head
systems are now joined into a readable decision surface. The review shows
numbered prose hunks, semantic impact and explicit unknowns, Sentinel findings,
affected Story Objects, supersession lineage, provider/Card/Mode provenance,
Tool Authority records, exact head comparison, and decision receipts before it
offers one safe next action.

The action guide reuses the authoritative workflows already exposed by the
Studio. It does not synthesize a browser-only merge path:

- edit and undo append proposal revisions;
- exact-span selection uses the partial-merge template and creation path;
- partial acceptance uses its independent materialize, reassess, and accept
  workbench;
- whole accept/reject opens the accepted-head decision surface;
- refresh re-reads the server gate instead of inferring eligibility locally.

Exact partial selection is disabled unless the server review is eligible, the
source preview applies to the selected candidate, both manuscript and story
state baselines are current, the proposal is undecided, and at least two exact
prose spans exist. Saving, opening, or materializing a proposal cannot move the
accepted manuscript head.

## Browser evidence

An isolated real Studio server was loaded with an integrity-valid rewrite,
passing Sentinel, source Patch Preview, Story Objects, provider/Card lineage,
and an unchanged accepted head. Browser automation observed:

- the server gate `eligible-for-separate-human-merge-review`;
- one readable numbered hunk with old/new line numbers and the verified raw
  unified diff still available;
- exact-match accepted-head and proposal/source receipts;
- three enabled and three disabled actions for the one-span fixture;
- partial selection disabled with `Requires at least two exact prose spans`;
- `Edit inert proposal` focused the bounded revision title field;
- `Open whole-change decision` selected the exact Writer proposal branch;
- one rendered review hunk, no horizontal page overflow at 1265px, and no
  observed console errors.

The browser pass was read-only with respect to the accepted manuscript. The
server used a disposable fixture and was stopped after validation.

## Acceptance evidence

- Prose diff, semantic impact, Sentinel findings, affected Story Objects,
  provenance, exact source context, and decision state appear in one joined
  review.
- Partial-merge and partial-acceptance integration tests preserve the accepted
  and discarded operation set, materialize an inert derived candidate, require
  an independently applicable Sentinel, and preserve recovery/replay lineage.
- Revision-control tests prove explicit authenticated accept is the only path
  that appends a new accepted manuscript version; rejection and losing race
  attempts preserve history without moving the head.
- Rewrite revision tests preserve append-only edit and rollback pointers. The
  review exposes both the selected and current revision IDs and digests.
- The UI names the corresponding API and CLI routes and invokes the existing
  functions that implement those routes.

## Verification

```text
node --check web/rewrite-variants.js

python3 -m unittest \
  tests.test_rewrite_review_ui tests.test_rewrite_variant_ui \
  tests.test_partial_merge_ui tests.test_partial_merge_acceptance_ui \
  tests.test_web_accessibility
Ran 35 tests — OK

python3 -m unittest \
  tests.test_branch_diff tests.test_branch_diff_surfaces \
  tests.test_continuity_sentinel tests.test_continuity_sentinel_ui \
  tests.test_partial_merge tests.test_partial_merge_acceptance \
  tests.test_partial_merge_acceptance_registration \
  tests.test_partial_merge_acceptance_ui tests.test_partial_merge_surfaces \
  tests.test_partial_merge_ui tests.test_rewrite_review \
  tests.test_rewrite_review_api_cli tests.test_rewrite_review_registration \
  tests.test_rewrite_review_ui tests.test_rewrite_variant_cli \
  tests.test_rewrite_variant_http_cli tests.test_rewrite_variant_manifest \
  tests.test_rewrite_variant_schemas tests.test_rewrite_variant_store \
  tests.test_rewrite_variant_surfaces tests.test_rewrite_variant_ui \
  tests.test_web_accessibility
Ran 137 tests — OK

git diff --check
```

## Files

- `web/rewrite-variants.js`
- `web/rewrite-variants.css`
- `web/index.html`
- `tests/test_rewrite_review_ui.py`
- `tests/test_rewrite_variant_ui.py`

## Truth boundaries

This closes the usable rewrite-review UI and verifies the exact decision,
partial-acceptance, rollback, stale-baseline, and accepted-head authority paths.
The eligible browser fixture is live execution evidence, not production data.
Automated decisions use owned fixtures and the operator-authorized proxy; they
are not mislabeled as genuine human literary review. Quality remains unmeasured.
