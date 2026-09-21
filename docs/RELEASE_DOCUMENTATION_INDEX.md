# Release documentation index

Status: implemented documentation surface; verified against the current source
revision by `scripts/verify_release_documentation.py`.

This is the shortest reliable way into Hapa Wisdom Studio documentation. It
separates what the product implements from what has actually run and from what
has been judged useful by a person. A green integrity check is not a literary
review, a configured model is not a live model, and an operational proxy is not
an author or canon decision.

## Choose your role

| I want to… | Start here | Authority boundary |
| --- | --- | --- |
| Operate or diagnose the local Studio | [Runbook](../RUNBOOK.md) | May start, stop, inspect, back up, and restore local infrastructure; does not approve prose or canon. |
| Write and review proposals | [Author guide](AUTHOR_GUIDE.md) | Proposals preserve their source; only an explicit human decision may advance accepted prose. |
| Integrate an agent or automation | [Agent integration guide](AGENT_INTEGRATION_GUIDE.md) | Authentication identifies a caller; it does not grant broader semantic or external-write authority. |
| Call an API or CLI command | [UI / API / CLI contract](API_CLI_UI.md) | UI, API, and CLI are adapters over the same durable services. |
| Interpret stored records | [Schema catalog](SCHEMA_CATALOG.md) | JSON Schema validates shape, not truth or quality. |
| Recover data or move a project | [Recovery guide](RECOVERY_GUIDE.md) | Restore is fresh-destination and explicit; code rollback never silently rewinds data. |
| Change the repository | [Contributing guide](../CONTRIBUTING.md) | Preserve append-only lineage, closed inputs, tests, and truthful evidence labels. |
| Understand architecture and ownership | [Architecture](ARCHITECTURE.md) and [ownership map](../OWNERSHIP_AND_INTEGRATION.md) | The Studio does not own providers, registry identities, or remote nodes. |

## Evidence vocabulary

Every release claim should use one of these classes:

- **Implemented**: code and contract exist at the cited revision.
- **Fixture verified**: a deterministic synthetic safe fixture exercised the
  path. This proves mechanics, not real-work quality.
- **Live executed**: the named runtime and exact input produced a receipt.
- **Proxy reviewed**: an authorized operational proxy checked reproducibility,
  integrity, privacy, or usability mechanics.
- **Genuine human reviewed**: a named person actually made the stated literary,
  canon, or product judgment. Absence is reported as `not measured`.
- **Quality measured**: a declared quality protocol, cohort, and thresholds
  produced evidence. Counts, latency, and model agreement are not substitutes.

## UI state and provenance contract

The UI must keep loading, empty, unavailable, failed, stale, partial, recovered,
and succeeded states distinct. Success means a proposal or receipt is ready; it
does not mean accepted. Every inspectable result should expose its project,
source version, actor, provider/model when applicable, time, input/output digest,
lineage, authority, and recovery action. Refreshing a view resumes from durable
state; it must not repeat a mutation.

The detailed interaction contract is
[`docs/roadmap/2026-09-20/UI_SPEC.md`](roadmap/2026-09-20/UI_SPEC.md).

## Known gaps at this revision

- The full development board is still active. This documentation release does
  not claim closure: the full attached prompt and board are not complete.
- Genuine author review, literary benefit, reader-effect quality, and canon
  judgment remain unmeasured unless a separate receipt explicitly says otherwise.
- Several media and external-owner integrations have local contracts without a
  live remote acknowledgement or generated result.
- Overwind publication is planned; a local outbox or adapter fixture is not a
  subscriber acknowledgement.
- A public project bundle is redacted metadata and cannot be restored. A private
  bundle is restorable and therefore must remain in trusted custody.
- Provider readiness is capability-specific and process-scoped. Re-probe after
  restart; configuration or reachability alone is insufficient.

The machine-readable map is `docs/release-surface-contract.json`. Its verifier
checks documentation paths, CLI commands, manifest interface keys, JSON schemas,
the public Guide allowlist, safe-fixture labels, and known-gap declarations.
