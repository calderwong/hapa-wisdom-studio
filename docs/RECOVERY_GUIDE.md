# Recovery guide

Recovery in Wisdom Studio is additive and evidence-preserving. First identify
whether the failure is a view, a durable job, a project transfer, the full local
workspace, or application code. These are separate recovery paths.

## Choose the smallest recovery scope

| Problem | Recovery surface | Invariant |
| --- | --- | --- |
| Browser lost connection | Reopen the durable run/record by ID | Do not resubmit the mutation. |
| Job interrupted | `ai-job recover`, inspect, then `resume` | Reuse committed checkpoints; stale source requires a new attempt. |
| One project must move | Private `project-bundle` | Restore only to a fresh database and artifact root. |
| Entire local Studio must recover | `workspace-backup` | Preserve all projects, append-only ledgers, and artifacts. |
| Application release is unhealthy | `hapa-wisdom-desktop rollback` | Roll back code/config; never silently restore old data. |
| Projection drift | Verified rebuild/replay command | Rebuild derived state from immutable inputs, not by editing history. |

## Whole-workspace backup

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB workspace-backup create BACKUP.hapa.zip --artifact-root ARTIFACT_ROOT
python3 -m hapa_wisdom_studio --db STUDIO_DB workspace-backup verify BACKUP.hapa.zip
python3 -m hapa_wisdom_studio --db UNUSED.sqlite3 workspace-backup restore BACKUP.hapa.zip RESTORED.sqlite3 --target-artifact-root RESTORED_ARTIFACTS
python3 -m hapa_wisdom_studio --db STUDIO_DB workspace-backup drill DRILL_DIRECTORY --artifact-root ARTIFACT_ROOT
```

Creation uses a consistent SQLite snapshot rather than copying an active main
file without its WAL. Verification closes the archive inventory, checks paths,
sizes, hashes, manifest digest, database integrity, and artifact references.
Restore refuses an existing target. A drill restores into a disposable fresh
destination and runs the recovery checks without replacing the live workspace.

## Project-scoped bundle

Preview in Settings or use the CLI:

```sh
python3 -m hapa_wisdom_studio --db STUDIO_DB project-bundle create PROJECT_ID PROJECT.private.hapa.zip --scope private --artifact-root ARTIFACT_ROOT
python3 -m hapa_wisdom_studio --db STUDIO_DB project-bundle verify PROJECT.private.hapa.zip
python3 -m hapa_wisdom_studio --db UNUSED.sqlite3 project-bundle restore PROJECT.private.hapa.zip RESTORED.sqlite3 --target-artifact-root RESTORED_ARTIFACTS
python3 -m hapa_wisdom_studio --db STUDIO_DB project-bundle drill PROJECT_ID DRILL_DIRECTORY --artifact-root ARTIFACT_ROOT
```

Private scope contains the selected project’s reachable rows, bodies, artifact
bytes, and absolute source pointers required for faithful recovery. It excludes
credentials and provider configuration but is still sensitive. Public scope is
redacted metadata: bodies and absolute paths are omitted, artifacts are described
but not embedded, and restore is intentionally forbidden.

The authenticated API provides
`GET /v1/projects/{projectId}/project-bundles/preview?scope=private|public` and
`POST /v1/projects/{projectId}/project-bundles/export`. Preview returns counts,
custody, restorability, and a digest; changing scope invalidates an older preview.

## Verification after restore

1. Keep writers stopped and the original data untouched.
2. Verify the archive before extraction; reject symlinks, traversal, duplicates,
   undeclared members, digest drift, and oversized content.
3. Restore to a fresh private destination.
4. Run `memory doctor`, `memory audit`, and the relevant replay/recovery checks.
5. Confirm expected project/record/artifact counts and foreign-key integrity.
6. Record the archive digest, manifest digest, source revision, target, checks,
   operator, and decision. Only then perform a separate explicit cutover.

For a safe fixture, use a disposable directory and synthetic manuscript. Passing
the drill is implementation/live-mechanics evidence, not genuine literary or
canon review. Failed drills preserve their diagnostics and must not overwrite a
previously good backup.

See [Rollback](../ROLLBACK.md) for code and compensating-event behavior.

