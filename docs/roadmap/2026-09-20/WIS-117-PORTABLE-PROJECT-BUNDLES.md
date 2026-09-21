# wis-117 — portable project, Card, story-state, and case bundles

Status: implemented and verified  
Implementation source: `23eefae` (`Build portable project bundle workflow`)  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC  
Quality truth: integrity and custody measured; literary quality not measured

## Acceptance mapping

1. **Manifest hashes every artifact — verified.**
   `hapa.wisdom-studio.project-bundle.v1` records SHA-256 and byte count for the
   scoped SQLite projection and every selected content-artifact blob. The
   canonical manifest has its own digest. Verification rejects closed-contract,
   member-set, path, symlink, size, digest, SQLite integrity, foreign-key,
   table-audit, and custody mismatches before restore writes.
2. **Private/public scopes are explicit — verified.**
   Private is restorable and explicitly includes manuscript bodies, artifact
   bytes, and absolute source paths. Public is metadata-only, omits bodies,
   paths, artifact bytes, credentials, provider config, and private titles, and
   is explicitly non-restorable. The Settings UI requires a scope-specific
   preview before enabling download and invalidates it on scope/project change.
3. **Fresh restore reconstructs current projections — verified.**
   Restore requires absent database and artifact destinations. Fixture proof
   preserves one project while excluding a second, one used Card and revision,
   Card Experience, original source path, artifact bytes, accepted head, and
   one accepted plus one rejected head-decision case. Full-schema operational
   proof preserved current accepted head, source ID/digest, temporal,
   knowledge, narrative-thread, Story Object, artifact, and event projections
   with `integrity_check=ok` and zero foreign-key errors.
4. **UI_SPEC states, provenance, and recovery — verified to scoped evidence.**
   Loading, preview-required, verified-private, verified-public, disabled
   download, failure/retry, privacy warning, exact counts/digest, and recovery
   boundaries are implemented. Controls are native and narrow CSS stacks all
   scope/count/boundary/action grids. Browser proof exercised project load,
   private preview, scope invalidation, public preview, and the committed private
   preview. Static UI tests cover the narrow contract; no genuine user feedback
   or literary judgment is claimed.

## Automated evidence

- Focused: `8` tests passed in `1.350s` across project export/verify/restore,
  authenticated API/CLI surfaces, public redaction, cross-project exclusion,
  tamper/non-fresh failures, and UI contract.
- Broader: `58` tests passed in `10.978s` across project bundles, whole-workspace
  recovery, content artifacts, release documentation, M6 status, web security,
  accessibility, and CLI regression.
- `node --check web/project-bundle.js`, JSON parsing for `hapa-node.json` and
  `schemas/project-bundle-manifest.schema.json`, Python AST parsing, and
  `git diff --check` passed.

## Full-schema operational drill

Source database: `/tmp/hapa-character-live.sqlite3` (read through an online
SQLite snapshot; source rows unchanged)  
Project: `project-dc2d65d1e0fc4e68`  
Accepted head: `msv-3a7cb441db994594`  
Bundle: `/tmp/wis117-project-bundle-drill/project.private.hapa.zip`  
Bundle SHA-256: `5ee7ec33650638eb3bca3f410ac1a4cf23415e69f76c0fdf4624e557cc9cf487`  
Manifest SHA-256: `668b2442fee63797e0368ca9a5133494cabe8919ce7412e3ebd18e2fed890eb2`  
Scoped database SHA-256: `e956018fb156f8f0a450aa7931980f6c824ec2992431195d7bbbd3e407412c25`  
Archive bytes: `90,594`; scoped SQLite bytes: `2,478,080`

The fresh restore retained one project, one manuscript version, one stable
source ID/digest, 36 story-state records, 23 lineage events, one temporal model
revision, one knowledge-state revision, and eight narrative-thread records.
The source fixture contained zero Cards, accepted/rejected decision cases, and
content artifacts; nonzero preservation of those categories is fixture evidence,
not relabeled as live evidence.

## Browser evidence

Exact committed source `23eefae` ran against the isolated consistent database
copy `/tmp/wis117-ui2.sqlite3` at `127.0.0.1:8825`, browser tab 18. The selected
project loaded as `Character Engine Live Proof`. A private preview returned
`Verified preview`, `scope=private`, enabled download, and preserved document
containment (`body.scrollWidth == documentElement.clientWidth == 1265`). The
preceding operational browser pass at `:8824` also verified public preview as
metadata-only, bodies/path omitted, and intentionally non-restorable after the
scope change disabled the old download. The final tab is left open for operator
evaluation. No download, restore, accepted-head change, canon mutation, provider
call, or quality claim occurred in the browser.

## Authority and residual truth

- API preview/export requires Studio authentication and accepts no filesystem
  destination. Restore is offline CLI-only and fresh-destination-only.
- Export/verify/restore never merge a live Studio, move accepted head, promote
  canon, invoke a model, dispatch external work, or imply Avatar participation.
- Operational proxy authority covers engineering choices only. Genuine author
  usability, privacy preference, and literary/canon judgments remain absent and
  are not fabricated.
