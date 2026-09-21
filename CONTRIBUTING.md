# Contributing to Hapa Wisdom Studio

Start with the [release documentation index](docs/RELEASE_DOCUMENTATION_INDEX.md),
then read the subsystem document and tests nearest your change. This repository
is local-first and append-only by design: preserving truth, custody, and recovery
is part of feature correctness.

## Change contract

1. State the user problem, scope, authority, source/version inputs, and recovery
   behavior before adding a surface.
2. Put durable behavior in a shared service. UI, authenticated API, and CLI are
   adapters; do not create a renderer-only mutation path.
3. Use a closed request schema, stable IDs, deterministic digests, and explicit
   actor/provenance/authority fields. Preserve prior revisions and discarded work.
4. Distinguish configured, implemented, fixture verified, live executed, proxy
   reviewed, quality measured, and genuine human reviewed in code and evidence.
5. Add loading, empty, unavailable, error, stale, partial, success, and recovery
   states where applicable. A successful proposal is not accepted prose.
6. Test unauthorized, malformed, stale, duplicate, interrupted, and recovery
   paths as well as the happy path.
7. Update the relevant audience guide, `docs/API_CLI_UI.md`, schema catalog,
   `hapa-node.json`, and public-doc allowlist when a public contract changes.
8. Emit an exact source/runtime revision and scoped receipt. Never embed private
   bodies, credentials, or absolute custody paths in a portable/public receipt.

## Local verification

Run the narrowest tests while iterating, then the related regression slice:

```sh
python3 scripts/verify_release_documentation.py --output /tmp/release-documentation.json
python3 -m unittest tests.test_current_release_documentation tests.test_release_documentation tests.test_public_docs
```

Use repository-owned synthetic safe fixtures in disposable databases. Do not
convert a synthetic pass into a real-manuscript, provider, Avatar, author, canon,
reader-effect, or creative-quality claim. If a real input is authorized, record
its custody and consent separately and keep bodies out of public evidence.

## Safety and compatibility

- Never delete or rewrite an append-only event to “fix” history; append a
  correction, supersession, invalidation, or compensating decision.
- Never copy an active SQLite main file as a backup. Use the backup service and
  prove a fresh-destination restore.
- Never place credentials in URLs, command arguments, renderer state, logs,
  reports, bundles, or examples.
- Default HTTP service exposure is loopback. Follow the documented TLS,
  authentication, origin, CSRF, timeout, size, and rate boundaries before any
  non-loopback publication.
- Preserve old deep links and stable record IDs or provide an explicit migration.

## Review checklist

- The source version and affected authority are visible.
- Unknown fields and stale or ambiguous inputs fail closed without partial writes.
- Retry/idempotency and restart recovery are tested.
- UI state, keyboard behavior, narrow layout, and non-color meaning are covered.
- Documentation matches executable command/route/schema names.
- Evidence reports what was *not* tested and who actually reviewed it.

