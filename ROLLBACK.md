# Rollback

Rollback is append-only and separates code, service, database, projection, and
external-owner recovery.

## Installed release rollback

```sh
hapa-wisdom-desktop status
hapa-wisdom-desktop rollback
# or select an exact verified release
hapa-wisdom-desktop rollback --release VERIFIED_RELEASE_ID
```

The lifecycle stops the managed service, creates a SQLite Online Backup API
snapshot, checks integrity, switches the immutable release link atomically,
starts the prior release, and requires `/health`. A failed health gate restores
the prior code/config/service state. The lifecycle ledger records the action.

## Database recovery

Code rollback does not restore an old database automatically. Restoring a
snapshot could discard later append-only events. If database recovery is
necessary, keep the failed database, restore the exact selected backup to a new
private path, verify `PRAGMA integrity_check`, `memory doctor`, `memory audit`,
and `memory replay`, then perform an explicit operator-controlled swap while
writers are stopped.

## Memory and workflow rollback

- Memory compaction rollback appends invalidations and replacement nodes;
  `memory rollback-verify` currently reports four invalidations and four exact
  replacements with no destructive delete.
- Revision, partial-merge, Card, job, media-handoff, and canon workflows append
  rejection/cancellation/rollback facts. They never rewind or erase immutable
  source or decision history.
- A local cancellation request is not a remote cancellation acknowledgement.
- Remote outputs remain draft until their owner-governed promotion; rollback
  does not fabricate retraction of already disclosed copies.

Never drop append-only tables or recursively delete an application-data root as
a rollback technique. Archive superseded releases/backups under the operator's
retention policy only after the current healthy release and recovery evidence
are verified.
