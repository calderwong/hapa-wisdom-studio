# Memory operations API and CLI

Hapa Wisdom Studio is the origin owner for its append-only memory records and
Wisdom candidates. Overwatch and Open Tasks may project work state, while Lore
may receive separately approved lessons; none of those projections replaces
the Studio store.

## Surface map

| Operation | Authenticated API | CLI |
|---|---|---|
| Doctor / replay integrity | `GET /v1/memory/doctor`; `GET /v1/memory/replay` | `memory doctor`; `memory replay` |
| Import and resume | durable `memory-import` AI job; AI-job resume/recover routes | `ai-job submit ... memory-import`; `ai-job resume|recover` |
| Import coverage | `GET /v1/memory/imports/{importId}` | `memory coverage IMPORT_ID` |
| Experience semantic zoom | `GET /v1/memory/experience-overview`; `GET /v1/memory/imports/{importId}/occurrences` | Read-only browser projection over the same store |
| Inspect/query | occurrence, representation, conversation, typed-record, and query reads below `/v1/memory` | `memory show|representations|list|query` and typed `*-show` commands |
| Evidence/context | `POST /v1/memory/capsules`; `POST /v1/memory/context-packets` | `memory capsule`; `memory packet` |
| RGB inference | bounded qualification primitive or durable `memory-role-inference` AI job | `memory rgb-qualify`; durable `ai-job` commands |
| Recursive compaction | bounded compile/invalidate/expand/evaluate primitives or durable `memory-compaction` AI job | `memory compact|compact-invalidate|compact-expand|compact-evaluate`; durable `ai-job` commands |
| Exact inheritance/recollection | `POST /v1/memory/inheritance-packets`; `POST /v1/memory/recollections` | `memory inheritance-packet`; `memory recollection` |
| Actor and scene work | durable `creative-actor` and `scene-work` AI jobs | durable `ai-job` commands |
| Card cases and mining | existing Card Governance case routes plus `/v1/wisdom-candidates` proposal/list/read/replay/decision | existing Card Governance commands plus `wisdom-candidates` |
| Benchmark | durable `memory-benchmark` AI job | `memory benchmark PROFILE...` or durable `ai-job` commands |
| Audit/export | `GET /v1/memory/audit`; `GET /v1/memory/export`; `POST /v1/memory/export-verifications` | `memory audit|export|export-verify` |
| Rebuild/rollback verification | `GET /v1/memory/rebuild-verification`; `GET /v1/memory/rollback-verification` | `memory rebuild-verify`; `memory rollback-verify` |

Long operations use the durable job plane. Each attempt has an immutable lease,
append-only heartbeats, unit checkpoints, explicit output commit status, linked
retry ancestry, and expiry-aware recovery. Request-lifetime primitives remain
available for small, bounded operations and use the same stores and contracts.

The Experience overview is body-free. A bounded phase episode is keyed by
immutable import ID and joins every witness to the exact representation that
the import captured. This preserves phase chronology across late imports and
representation changes. See `docs/MEMORY_EXPERIENCE_BROWSER_2026-09-20.md`.

## Security and authority

Every `/v1/memory` and `/v1/wisdom-candidates` route passes through the existing
Studio request gate: exact Host validation, URL-credential rejection, bounded
rate and body classes, read deadline, and bearer-or-same-origin-session
authentication. Browser mutations additionally require exact Origin and a
session-bound double-submit CSRF value. Bearer credentials are header-only.

Wisdom candidate decisions replace any caller-supplied actor with the
authenticated human operator identity. Approval means permission to author a
separate governed Card revision; it does not mutate the Card. Memory writes are
append-only evidence, candidate, structured-state, compaction, or orientation
records. They do not accept prose, move an accepted head, promote canon, prove
Avatar participation, or write an external system.

## Portable export boundary

`hapa.memory-portable-manifest.v1` is intentionally body-free. It carries stable
record IDs, record digests, timestamps, collection counts, witness counts, and
source-blob digest/media-type/byte-count metadata. It does not carry raw or
normalized bodies, source/database paths, access tokens, API keys, private
keys, or external-publication claims. Verification re-seals the closed contract
and performs no database write.

Rebuild verification proves the SQLite replay, portable manifest, and source
blob prerequisites without rebuilding in place. Rollback verification reports
append-only compaction invalidations and replacement lineage; destructive
deletion is neither required nor exposed.

## Verification

Focused coverage lives in `tests/test_memory_operations.py` and
`tests/test_memory_surfaces.py`. It verifies direct/CLI parity, bearer
authentication, closed queries, browser CSRF/origin enforcement, body-free
portable exports, tamper rejection, and read-only doctor/audit/rebuild/rollback
operations. `tests/test_memory_experience_ui.py` adds virtualized keyboard UI,
semantic-zoom, RGB-label, no-model, and read-only route coverage.
