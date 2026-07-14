# Desktop package and service lifecycle

Hapa Wisdom Studio now has one local installable release artifact and one
restart-safe macOS user service. The package is intentionally local and
unsigned until a release owner supplies Apple signing and notarization
authority. Building or testing it does not install, load, start, sign,
notarize, or publish anything.

## One artifact

`hapa-wisdom-desktop build dist` creates exactly one
`hapa-wisdom-studio-<releaseId>.hwsbundle` ZIP artifact. Its closed
`hapa.wisdom-studio.desktop-release-bundle.v1` manifest content-addresses every
file and derives the release ID from the complete payload plus the web-bundle
digest. ZIP timestamps, ordering, modes, and JSON serialization are
deterministic when the source and supplied build timestamp are unchanged.

The artifact contains:

- `payload/app/hapa_wisdom_studio/*.py`: the complete dependency-free service,
  domain, API, CLI, AI-job, package, and lifecycle code;
- `payload/app/web/*`: the exact Studio HTML, CSS, and JavaScript bundle served
  by that release—not a sibling source directory;
- `payload/schemas/*.json`: every portable Studio contract, including the
  package, service-config, service-status, and backup schemas;
- `payload/hapa-node.json`, `payload/README.md`, and `payload/LICENSE`;
- `runtime/service_runner.py`: the credential-safe LaunchAgent entry point;
- `runtime/control_runner.py`: the integrity-checking human control launcher;
- `control/Hapa Wisdom Studio.command`: the double-clickable control menu.

It never contains the database, bearer token, manuscripts, source research,
provider credentials, logs, backups, tests, caches, or the external
`boba-tea-strum-set` corpus. The build verifies that every local HTML asset
reference exists, syntax-checks every JavaScript file with `node --check`,
parses every packaged JSON schema and manifest, and records one aggregate web
digest. Installation independently rejects path traversal, symlinks, duplicate
archive names, unmanifested files, oversized archives, digest drift, and a
release-ID mismatch.

## Build, verify, and install

```bash
# Developer build; this writes only the selected output directory.
hapa-wisdom-desktop build dist

# Verification refuses the intentionally unsigned artifact unless the operator
# explicitly acknowledges that local-only state.
hapa-wisdom-desktop verify-package \
  dist/hapa-wisdom-studio-*.hwsbundle \
  --allow-unsigned-local

# Local installation. Omit --no-start to verify live health immediately.
hapa-wisdom-desktop install \
  dist/hapa-wisdom-studio-*.hwsbundle \
  --allow-unsigned-local
```

Installation copies the immutable payload to a content-addressed release
directory, caches the exact artifact for repair/rollback, switches the
`current` symlink atomically, writes a private closed config, installs the
human control menu, and then creates or updates the user LaunchAgent. An
unrelated file at the LaunchAgent or desktop-control path blocks installation;
the lifecycle never overwrites it.

## Human controls

Double-click `~/Applications/Hapa Wisdom Studio.command` for a numbered menu:

1. Open Studio
2. Start
3. Stop
4. Restart
5. Status
6. Reload
7. Repair
8. Roll back

The equivalent direct commands are:

```bash
hapa-wisdom-desktop start
hapa-wisdom-desktop stop
hapa-wisdom-desktop restart
hapa-wisdom-desktop status
hapa-wisdom-desktop reload
hapa-wisdom-desktop repair
hapa-wisdom-desktop repair --choose-open-port
hapa-wisdom-desktop paths
hapa-wisdom-desktop open
```

`status` and `paths` show the local UI URL plus data, database, backup, log,
release, LaunchAgent, and desktop-control locations. They report only whether a
private authentication file exists and has safe permissions; they never return
its path or value.

## Explicit local paths

| Purpose | Default path | Lifecycle rule |
|---|---|---|
| Versioned releases and runtime | `~/Library/Application Support/Hapa Wisdom Studio/` | Private owner-only directories; immutable releases plus atomic `current` link |
| Live data and append-only SQLite stores | `~/.hapa-wisdom-studio/wisdom-studio.sqlite3` | External to every release; never replaced by install, upgrade, repair, or rollback |
| Lifecycle backups | `~/.hapa-wisdom-studio/backups/` | SQLite online backups with integrity check, SHA-256 sidecar, and no automatic restore |
| Service logs | `~/Library/Logs/Hapa Wisdom Studio/` | Separate stdout/stderr files; quiet HTTP request logging and no credentials |
| LaunchAgent | `~/Library/LaunchAgents/ai.hapa.wisdom-studio.plist` | Atomic, owner-private, managed-shape update only |
| Human control | `~/Applications/Hapa Wisdom Studio.command` | Credential-free menu that loads only an integrity-verified release |

The existing live token at `~/.hapa-wisdom-studio/node.token` is reused
byte-for-byte and only tightened to owner read/write permissions. A new token is
created only when no authentication file exists. Repair does not rotate a live
token. Provider and Hermes token files remain separately owned and are not
copied into the desktop package or LaunchAgent.

The private service config also pins
`storyboardTimeoutSeconds: 300`, the server's supported maximum. The service
runner projects it internally to
`HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS=300` before importing the app,
so novel-scene Storyboard calls are not left at the shorter 240-second default.
Upgrade, rollback, reload, and repair preserve that non-secret setting; desktop
status reports its effective value. It remains absent from renderer state and
process arguments.

## LaunchAgent and credential boundary

The LaunchAgent `ProgramArguments` contain only:

1. the verified Python executable;
2. the stable service runner;
3. `--config`;
4. the private config path.

There is no bearer value, provider token, token-file argument, URL credential,
shell command, or source-repo path in the process arguments. The private config
holds the authentication-file path and local storage paths; the service runner
checks its ownership and mode, verifies every installed payload digest before
importing code, validates the authentication file as a private regular file,
and reads the token directly into process memory. It never prints the config or
token. The server serves the packaged `app/web` directory and uses signed
same-origin cookies for the renderer, so the browser receives no bearer token.

The LaunchAgent uses `RunAtLoad`, restarts after unsuccessful exits, throttles
crash loops, applies an owner-only umask, and keeps stdout/stderr in the explicit
log directory. Stop unloads the job instead of killing an unknown PID. Start
requires both a successful launchd transition and public `/health` evidence
with `nodeId: hapa-wisdom-studio`.

## Port conflicts

Before starting, the lifecycle probes the configured loopback port. Three
states are distinct:

- `available`: launch may proceed;
- `wisdom-studio`: it is accepted only when the same LaunchAgent reports the
  managed process running;
- `occupied-by-another-service`: start fails without killing, adopting, or
  inspecting the other process's arguments.

`repair --choose-open-port` scans the next bounded loopback range, records the
old and new non-secret port in the append-only lifecycle ledger, rewrites the
private config atomically, reloads the LaunchAgent, and verifies the new health
endpoint. An unmanaged Studio already on the port also fails closed; it is not
silently adopted.

## Upgrade and rollback

```bash
hapa-wisdom-desktop upgrade NEW_RELEASE.hwsbundle --allow-unsigned-local
hapa-wisdom-desktop rollback
hapa-wisdom-desktop rollback --release VERIFIED_RELEASE_ID
```

Upgrade verifies and stages the new artifact before stopping the active job.
It then creates a consistent SQLite online backup and runs `PRAGMA
integrity_check` before changing the release link. If backup creation fails,
the old service is restarted and no activation occurs. After activation, the
new release must pass `/health`; otherwise the prior release link, runtime
assets, config, and LaunchAgent are reactivated.

Rollback follows the same stop, backup, atomic-link, and health gates. It never
automatically restores an older database snapshot: doing so would discard
append-only events written after the snapshot. Backups are explicit recovery
evidence for a human-controlled recovery procedure, not a hidden downgrade of
local truth. Release switches, backups, repairs, port moves, and reverts append
hash-linked records to the private lifecycle JSONL ledger; ledger mutation
fails replay.

## Signing and notarization boundary

The current artifact truthfully declares:

- `state: unsigned-local`;
- `codeSigned: false`;
- `notarized: false`;
- explicit unsigned-local acknowledgement required for install/upgrade.

Producing a broadly distributable `.app` or `.pkg` requires authority that is
not present in this repository: an Apple Developer ID identity, access to its
private signing key, the correct team/bundle identifiers and entitlements, and
authorized notarization credentials. This implementation does not request,
create, export, log, or use those credentials and does not claim Gatekeeper or
notarization approval. A release owner must provide that authority in a
separate approved release process.
