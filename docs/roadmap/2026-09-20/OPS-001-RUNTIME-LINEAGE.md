# OPS-001 — Authoritative source, runtime and release lineage
Date: 2026-09-21 (America/Los_Angeles)
Status: verified for continuation; no checkout, database or runtime mutation performed

## Decision
The authoritative continuation checkout for draining the Wisdom Studio board is:

- root: `/Users/calderwong/Documents/Codex/2026-05-27/can-you-do-a-servey-of/work/hapa-wisdom-memory-wisdom-20260919`
- branch: `codex/memory-wisdom-v2-20260919`
- current commit: `e8385cf1bc288583ae0120866409e7015010dfc7`
- application/runtime implementation commit loaded by the current :8812 process:
  `b0c22ed846a54d4e68cb9f241967965b15ad23f3`

Commit e8385cf adds only roadmap/audit/prototype documentation. A path-scoped
comparison between b0c22ed and e8385cf found no changes in
`hapa_wisdom_studio/`, `web/`, `schemas/`, or `tests/`. The running
process is therefore application-code equivalent to the continuation HEAD.

`/Users/calderwong/Desktop/hapa-wisdom-studio` remains the clean `main`
baseline at `d95c4e7bc9cbc82caec074fc85e4b67610dd4d85`. It is the common ancestor
and configured remote checkout, 29 commits behind the continuation branch.
Do not copy or overwrite either checkout. Integrating the continuation branch
into main is a separate explicit review/merge action.

## Live evaluation binding
| Item | Verified value |
| --- | --- |
| Studio | PID26804, loopback `127.0.0.1:8812`, cwd = continuation checkout |
| Start time | 2026-09-20 15:59:51 -0700 |
| Command | `python -m hapa_wisdom_studio --db <database> serve --host 127.0.0.1 --port 8812` |
| Database | `reports/memory-wisdom/2026-09-19T181302-0700/memory-97-message-recollection-v9.sqlite3` |
| Database SHA-256 at audit | `3337bb0a83bc516d00b6f29ce032d7e3bc4d85fad3f1eefa6a4ddca57e18c33e` |
| Database size / health | 52,506,624 bytes; SQLite integrity `ok`; one project; 160 Cards |
| Provider config | `reports/mwp-043-inheritance-lab/2026-09-20/provider-config.json` |
| Provider config SHA-256 | `003f23449b2f7435a31cfe20a7367efd3a860ccfac593b918ab7d3ffe2a68b2d` |
| Provider | oMLX PID98646, cwd `/Users/calderwong/AI/omlx-070-upgrade`, loopback port8000 |
| Selected model | `qwen38-flash-next`, max model length262144 |
| Package release | `0.1.0-4f0e1bee1d717f56`, artifact digest `3307c95463987b775f9ba823c6ec531e367f8498473c631c0da39a286475ef6e` |

The oMLX model-list endpoint also exposes several additional local models and
aliases. Their presence does not make them qualified for a Studio capability;
the pinned provider config and capability canaries govern readiness.

Authenticated Studio endpoints correctly returned 401 without credentials.
This audit did not read, print or change a token. The visible UI and previous
MWP-073 receipt remain the current authenticated readiness evidence.

## Truth boundaries
- The database digest is a point-in-time identity for the active evaluation
  database, which is mutable append-only application state. It is not a backup.
- The final release artifact is a pinned deployment artifact. It is not the
  editable source checkout and does not include user data.
- The Desktop main checkout is a clean baseline, not the current feature source.
- The :8814 interaction prototype is documentation-only and is not connected to
  the evaluation database or provider.
- oMLX model presence is not literary quality, Avatar participation or genuine
  human judgment.

## Continue / launch
Continue implementation from the continuation checkout above. Do not restart the
healthy current evaluation process merely to pick up documentation-only commits.

If :8812 must be recreated after a deliberate stop, run from the continuation
checkout with the exact relative database and provider-config paths:

```sh
HAPA_WISDOM_STUDIO_PROVIDER_CONFIG=reports/mwp-043-inheritance-lab/2026-09-20/provider-config.json \
python3 -m hapa_wisdom_studio \
  --db reports/memory-wisdom/2026-09-19T181302-0700/memory-97-message-recollection-v9.sqlite3 \
  serve --host 127.0.0.1 --port 8812
```

Before any database recovery experiment, use the SQLite Online Backup API and
restore to a new private path. Never replace this live database with a raw file
copy or roll it backward automatically.

## Verification performed
- Both checkouts clean at inspection.
- Worktree list, ancestry and 29-commit divergence verified.
- Continuation branch connectivity check passed.
- Runtime cwd/command/start time and listening ports verified.
- Provider-config environment binding verified without exposing secrets.
- Database digest, size, integrity, project count and Card count verified read-only.
- oMLX model list verified read-only; selected model present.
- Current release/provider receipts re-read.

This receipt satisfies OPS-001. It selects a continuation source and records the
runtime/release relationship; it does not merge, deploy, restart or mutate data.

