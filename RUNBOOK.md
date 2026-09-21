# Hapa Wisdom Studio Runbook

Run from the repository root. Keep database, export, and token paths outside
the repository and do not place credentials in URLs, arguments, reports, or
portable manifests.

Use an operator-owned private directory for the placeholders below. For a safe
fixture, use a disposable database, synthetic prose, and a disposable artifact
root; a fixture drill proves mechanics only, not literary quality or real-data
recovery. See `docs/RECOVERY_GUIDE.md` for custody and cutover details.

## Launch and readiness

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB serve --host 127.0.0.1 --port 8812
python3 -m hapa_wisdom_studio --db STUDIO_DB health
python3 -m hapa_wisdom_studio --db STUDIO_DB readiness
python3 -m hapa_wisdom_studio --db STUDIO_DB capabilities
```

For the tested oMLX profile, set
`HAPA_WISDOM_STUDIO_PROVIDER_CONFIG=reports/mwp-043-inheritance-lab/2026-09-20/provider-config.json`
before launch. The provider must still be re-probed/reverified after each
server process start; saved configuration is not live readiness.

Installed desktop lifecycle:

```sh
hapa-wisdom-desktop status
hapa-wisdom-desktop start
hapa-wisdom-desktop restart
hapa-wisdom-desktop repair
hapa-wisdom-desktop paths
```

## Doctor, audit, replay, and status

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB memory doctor
python3 -m hapa_wisdom_studio --db STUDIO_DB memory audit
python3 -m hapa_wisdom_studio --db STUDIO_DB memory replay
python3 -m hapa_wisdom_studio --db STUDIO_DB memory rebuild-verify
python3 -m hapa_wisdom_studio --db STUDIO_DB memory rollback-verify
python3 -m hapa_wisdom_studio --db STUDIO_DB memory m6-status
```

These commands are read-only. Stop if SQLite integrity, append-only triggers,
record replay, portable-manifest validation, or source-blob prerequisites fail.

## Durable job resume and cancellation

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job list PROJECT_ID
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job show PROJECT_ID JOB_ID --events
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job wait PROJECT_ID JOB_ID --timeout 30
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job cancel PROJECT_ID JOB_ID --reason "Operator pause"
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job resume PROJECT_ID JOB_ID --reason "Resume exact checkpoints"
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job replay PROJECT_ID JOB_ID
python3 -m hapa_wisdom_studio --db STUDIO_DB ai-job recover PROJECT_ID
```

Cancellation is cooperative: it rejects late local results but does not claim a
remote provider stopped. Resume appends a child attempt and reuses committed
checkpoints; it does not replay completed units.

## Portable export and verification

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB memory export > PORTABLE_MANIFEST.json
python3 -m hapa_wisdom_studio --db STUDIO_DB memory export-verify PORTABLE_MANIFEST.json
```

Inspect `custody`: all body/path/credential inclusion flags must be false and
`opaqueOriginReferencesPreserved` true. The manifest is an inventory and
verification envelope, not a raw-data backup or external-publication receipt.

## Backup and restore verification

Before deployment, upgrade, or a recovery experiment, stop or quiesce writers.
Never copy only an active WAL main file. The following commands use a consistent
SQLite snapshot, close and hash the archive inventory, and refuse a non-fresh
restore target:

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB workspace-backup create BACKUP.hapa.zip --artifact-root ARTIFACT_ROOT
python3 -m hapa_wisdom_studio --db STUDIO_DB workspace-backup verify BACKUP.hapa.zip
python3 -m hapa_wisdom_studio --db UNUSED.sqlite3 workspace-backup restore BACKUP.hapa.zip RESTORED.sqlite3 --target-artifact-root RESTORED_ARTIFACTS
python3 -m hapa_wisdom_studio --db STUDIO_DB workspace-backup drill DRILL_DIRECTORY --artifact-root ARTIFACT_ROOT
```

For one writing project, preview custody in Settings or use:

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB project-bundle create PROJECT_ID PROJECT.private.hapa.zip --scope private --artifact-root ARTIFACT_ROOT
python3 -m hapa_wisdom_studio --db STUDIO_DB project-bundle verify PROJECT.private.hapa.zip
python3 -m hapa_wisdom_studio --db UNUSED.sqlite3 project-bundle restore PROJECT.private.hapa.zip RESTORED.sqlite3 --target-artifact-root RESTORED_ARTIFACTS
python3 -m hapa_wisdom_studio --db STUDIO_DB project-bundle drill PROJECT_ID DRILL_DIRECTORY --artifact-root ARTIFACT_ROOT
```

A private project bundle is restorable and contains project bodies plus any
included artifact bytes and source pointers; it is sensitive. Public scope is
redacted metadata, omits bodies and absolute paths, and cannot be restored.
Changing preview scope invalidates the earlier preview. The desktop `upgrade`
and `rollback` commands also create and integrity-check a whole-workspace backup
automatically. Do not replace live data until the fresh restore passes integrity,
doctor, audit, replay, expected-count, and artifact-reference checks and an
operator explicitly selects that exact archive.

## Release, rollback, and cleanup

```sh
hapa-wisdom-desktop build dist
hapa-wisdom-desktop verify-package dist/RELEASE.hwsbundle --allow-unsigned-local
hapa-wisdom-desktop upgrade dist/RELEASE.hwsbundle --allow-unsigned-local
hapa-wisdom-desktop rollback
```

Rollback switches to a prior verified code release after creating a new online
backup and health-checking the destination. It never automatically restores an
old database, because that would erase later append-only events.

Cleanup is conservative: stop disposable test servers, remove only explicitly
identified temporary databases/build output after their evidence digest is
recorded, and retain source witnesses, append-only ledgers, current backups,
and active release data. Never recursively target a home directory, workspace
root, or unresolved variable. No cleanup is required for the live 8812
evaluation database.
