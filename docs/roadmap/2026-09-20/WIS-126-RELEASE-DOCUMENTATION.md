# WIS-126 — Release documentation evidence

Status: acceptance satisfied for the documentation release at implementation
revision `582f30f7114aa8008ed3499c4327cfac84769343`.

## Delivered

- One public release index routes operator, author, agent, schema, API/CLI/UI,
  recovery, and contributor audiences to an explicit entry point.
- New author, agent-integration, schema, recovery, and contributor guides use
  safe synthetic examples and state their authority and custody boundaries.
- The runbook now names current whole-workspace and project-bundle create,
  verify, restore, and drill commands, including private/public consequences and
  fresh-destination restore.
- `IMPLEMENTATION_STATUS.md` no longer claims the expanded full prompt is
  complete. It distinguishes the earlier bounded MWP release slice from the
  active development board and keeps genuine literary/canon evidence unclaimed.
- The in-app Guide allowlist now exposes all eight audience guides read-only,
  with repository-relative provenance, byte count, and SHA-256 digest.
- `docs/release-surface-contract.json` and
  `scripts/verify_release_documentation.py` check the audience map against the
  live CLI parser, `hapa-node.json` interface keys, JSON schemas, safe-fixture
  labels, known gaps, and the exact Guide allowlist. The receipt contains no
  document bodies, private paths, database changes, canon changes, or writeback.
- The existing MWP-072 required-document set and schema were expanded from 13
  to 20 documents so the legacy release receipt cannot silently omit the new
  entry points.

## Verification

Focused and integration regression command:

```text
python3 -m unittest \
  tests.test_current_release_documentation \
  tests.test_release_documentation \
  tests.test_public_docs \
  tests.test_public_docs_surfaces \
  tests.test_desktop_package \
  tests.test_workspace_backup \
  tests.test_project_bundle \
  tests.test_project_bundle_surfaces \
  tests.test_project_bundle_ui
```

Result: 32 tests passed in 6.038 seconds. This includes deterministic safe
fixtures, packaged-public-document inclusion, authenticated public-doc routes,
loopback extracted-package service delivery, and current recovery regressions.

Exact-revision verifier:

```text
python3 scripts/verify_release_documentation.py \
  --source-revision 582f30f7114aa8008ed3499c4327cfac84769343 \
  --health-url http://127.0.0.1:8826/health \
  --operational-proxy-reviewed \
  --output docs/roadmap/2026-09-20/wis126-release-documentation-verification.json
```

- HTTP 200, `ok: true`, node `hapa-wisdom-studio`
- 8 audience documents and 8 representative release schemas matched
- receipt digest:
  `7c4415beadb74235195e21f2a2c4d7e5ed36cd14c74f91c8f083795858913698`
- receipt-file SHA-256:
  `12adb8f2af9068b8cc99ddadaca823a3547283687cbf6e118ff045f1ac580f14`
- contract SHA-256:
  `c878a483790812470b7827728d641de5bf17d3fc883c18772f311397561c0900`

## Live UI review

The exact implementation revision ran on loopback port 8826 over the consistent
WIS-117 evaluation database. In-app browser tab 19 showed:

- the Guide dialog with all eight new audience entries plus the prior allowlist;
- the Release documentation body, evidence vocabulary, UI state/provenance
  contract, and explicit incomplete-board/known-gap statement;
- the Recovery guide with current workspace/project commands and private/public
  custody consequences;
- repository-relative source provenance, document digest, and the read-only
  packaged-source label;
- `body.clientWidth == body.scrollWidth == 1265`, with no page-level horizontal
  overflow in the inspected desktop viewport.

The tab is left open as a handoff on the Recovery guide. No download, restore,
provider call, accepted-state change, or canon change was triggered by this UI
review.

## Evidence classification and residual boundary

| Claim | Evidence |
| --- | --- |
| Implemented | Exact source revision and machine contract verification |
| Fixture verified | 32-test synthetic/package/API/recovery regression slice |
| Live executed | Exact revision served successfully; Guide and two documents inspected in browser |
| Proxy reviewed | Calder-authorized Codex operational review of navigation, wording, provenance, recovery, and layout |
| Genuine human literary/canon review | Not performed and not claimed |
| Documentation usability quality study | Not measured; browser inspection is not a user study |

This card publishes accurate documentation for the shipped local surfaces. It
does not close the full prompt, certify any model, establish literary benefit,
approve canon, acknowledge an unavailable external owner, or complete the
remaining board.

