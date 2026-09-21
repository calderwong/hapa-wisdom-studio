# wis-122 — complete workspace backup, restore, repair, and rebuild

Date: 2026-09-20 PDT  
Truth class: verified implementation; automated fixture evidence; read-only backup of the running `:8812` workspace and isolated fresh restore  
Production boundary: the running `:8812` process and its source database were not stopped, replaced, migrated, or mutated.

## Result

The Studio now has a closed whole-workspace recovery contract. It creates an
online SQLite snapshot, seals a full-table row/digest audit and custody counts,
includes every referenced content-addressed blob, verifies the archive before
writing, restores only to absent destinations, and can rebuild only derived
Card/Experience projections and storyboard head pointers.

The recovery boundary is intentionally offline and fail-closed. It never merges
histories, replaces a live database, silently drops a rejected case, or moves an
accepted manuscript head. Receipts distinguish integrity/custody proof from
literary quality with `qualityMeasured: false`.

## Acceptance evidence

### Fresh restore reproduces heads and health

- The focused fixture created an accepted manuscript head, source document and
  source path, rejected head decision, rejected storyboard, Card/Experience
  data, and content-addressed artifact.
- Fresh restore reproduced the complete table audit and custody summary. The
  accepted head ID, rejected decision, source pointer, artifact bytes, and
  artifact verification remained exact.
- SQLite `integrity_check` returned `ok`; foreign-key errors were zero.
- Restore rejects any pre-existing database or artifact destination.

### Corruption is reported before mutation

- Archive verification checks the manifest digest, exact member set, duplicate
  and unsafe paths, expanded-size bound, database and artifact byte counts and
  SHA-256 digests, full table audit, custody counts, SQLite integrity, and
  foreign keys.
- The corruption test alters an artifact member. Restore returns the named
  `workspace_backup_artifact_corrupt` failure and creates neither destination.
- Symlinked roots/files, root-escaping artifact paths, malformed manifests, and
  incomplete member sets fail closed.

### Projection repair stays bounded

- Recovery rebuilt Card/Experience projections from append-only events and
  repaired a deliberately cleared storyboard head pointer.
- The report explicitly records `sourceLedgerRowsChanged: 0`, repair event
  count, per-chain evidence, and `manuscriptHeadUnchanged: true`.
- There is no automatic live restore or manuscript/canon repair path.

### Running-workspace drill

The running `:8812` source database was backed up online and restored under an
isolated `/private/tmp` directory. The source remained live throughout.

- Source database: 52,506,624 bytes.
- Archive: 14,120,631 bytes; SHA-256
  `ac519fcf1118c39d5b9bd79a70f5410474f72e73d8fe68313f552bda2d70c325`.
- Manifest SHA-256:
  `121284bc405b90c989c10484f34f8976ba58730da21a4a65db83f1ff35c7f74b`.
- Custody equivalence: true; projects 1, accepted heads 1, accepted versions 1,
  source documents 1, source pointers 1, Card Experience events 1.
- Health after fresh restore and projection rebuild: integrity `ok`, zero
  foreign-key errors, zero repairs required, source ledger rows changed 0.
- The source fixture contained zero rejected head/semantic decisions and zero
  content artifacts. Preservation of those nonzero cases is therefore fixture
  evidence, not mislabeled live evidence.

Preflight storage capacity was 558,962,843,648 strict-free bytes and
2,954,864,650,151 macOS-available bytes. Purgeable capacity was not treated as
already-free blocks.

## Operator contract

`python3 -m hapa_wisdom_studio workspace-backup` exposes `create`, `verify`,
`restore`, `rebuild-projections`, and complete `drill` commands. The manifest is
registered as `schemas/workspace-backup-manifest.schema.json`; README documents
the offline/fresh-destination and quality-truth boundaries.

## Verification

```text
python3 -m unittest tests.test_workspace_backup
Ran 4 tests — OK

python3 -m unittest tests.test_workspace_backup tests.test_artifact_store tests.test_artifact_store_surfaces tests.test_storyboard tests.test_experience_store tests.test_desktop_lifecycle tests.test_desktop_cli
Ran 49 tests — OK

python3 -m json.tool schemas/workspace-backup-manifest.schema.json
python3 -m json.tool hapa-node.json
python3 -m compileall -q hapa_wisdom_studio
git diff --check
```

## Files

- `hapa_wisdom_studio/workspace_backup.py`
- `hapa_wisdom_studio/cli.py`
- `schemas/workspace-backup-manifest.schema.json`
- `tests/test_workspace_backup.py`
- `README.md`
- `hapa-node.json`

## Truth boundaries

This closes deterministic workspace custody, corruption detection, fresh
restore, and bounded projection recovery. It does not claim genuine human
literary review, quality improvement, a production restore, a deployed release,
or preservation of a nonzero live rejected/artifact case where the live source
contained none.
