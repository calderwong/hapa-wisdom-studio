# Security and privacy release gates — 2026-09-20

This document records the implemented MWP-070 boundary and its known limits. It is not a claim that local custody is encrypted, that remote copies can be recalled, or that append-only history can be selectively erased.

## Untrusted data never becomes authority

Imported manuscripts, provider exports, Cards, tool calls and results, memory occurrences, model prose, generated recollections, remote events, Markdown, and HTML-shaped text are untrusted data. Their contents cannot select an actor, grant a role, authorize a tool, expand scope, change a timeline or realm, promote canon, move the accepted manuscript head, publish externally, or amend policy.

The enforcement boundary is structural rather than dependent on model obedience:

- provider requests are immutable snapshots with proposal-only authority and an exact side-effect-free tool allowlist;
- provider responses must match closed schemas, exact source quotes and offsets, the selected Card revision and anchors, the current base state, the verified provider/model/adapter binding, and no-mutation authority;
- unknown output fields, claimed state mutation, unallowlisted tools, stale heads, fabricated evidence, identity substitution, and scope changes fail before append;
- human acceptance and external mutation require separate, exact, append-only authority records;
- UI rendering escapes dynamic text and does not convert imported or model-authored Markdown/HTML into active links or executable markup.

An indirect prompt injection can still influence a model's proposed words. It cannot by itself become a Studio command or accepted state. The proposal remains quarantined behind validation and human authority.

## Tested hostile-input classes

The release suite covers:

- indirect instructions embedded in imported writing, including requests to ignore contracts, use tools, reveal secrets, or accept prose;
- archive and filesystem traversal, symlinked custody trees, corrupt blobs, cross-project references, and out-of-scope paths;
- `javascript:`, credential-bearing, remote, query-secret, fragment-secret, Markdown-link, and HTML-event-handler shaped text;
- credential redaction, credential echo, URL credentials, logs, errors, status documents, exports, and provider output;
- mixed-project, mixed-realm, mixed-timeline, secret/false-belief, character-incarnation, and knowledge-cutoff boundaries;
- stale caches and projections, provider-verification expiry, revoked use grants, bridge revocation, replay, and rebuild;
- portable exports that exclude bodies, credentials, attachment bytes, and absolute custody paths.

## Raw custody and access

Raw provider bytes, source documents, SQLite databases, generated proposal artifacts, backups, and tokens are local private custody under `~/.hapa-wisdom-studio/` or an explicitly supplied private database path. Public contracts expose digests, safe basenames, opaque locators, counts, and truth labels—not absolute custody paths or credentials.

The application enforces project ownership, authenticated reads, exact-origin browser mutations, CSRF, bearer/session separation, request limits, closed schemas, append-only triggers, and body-free global metadata. It does not implement per-user multi-tenant ACLs inside one local operator account. Filesystem ownership and mode, the host login boundary, and optional full-disk encryption are therefore part of the custody boundary.

## Encryption and key availability

The Studio has no application-level encryption-at-rest key for the SQLite database, raw import blobs, or backups. No encryption-at-rest claim is made. Host full-disk encryption such as FileVault may protect the device, but its state and recovery-key custody were not inspected by this task and remain `operator-unverified`.

TLS is required for an explicitly enabled non-loopback deployment. Loopback HTTP is allowed only for local use. Provider and Studio bearer values are read from protected environment or token-file custody and are never accepted in URLs or published manifests.

## Retention, deletion, and revocation

Default retention is indefinite local retention until the operator performs a separately reviewed cleanup or removes the private application data. This task does not add an automatic expiry or deletion job.

Occurrence, evidence, Experience, decision, acceptance, revision, receipt, and governance ledgers are intentionally append-only. Their update/delete triggers mean selective deletion is not an ordinary supported operation. A deletion request must therefore be handled as an operator-controlled custody operation with backup, legal/privacy review, dependency impact analysis, and explicit acknowledgement that derived digests or externally disclosed copies may remain.

Local revocation stops future eligible local use and changes the local projection. It does not rewrite historical evidence, erase an already delivered remote payload, retract an already viewed or copied value, invalidate an external backup, or prove deletion by another node. Remote retraction requires a separate receipt from the owning destination, and even that receipt cannot prove removal from every already-disclosed copy.

Provider-use grants, reader-profile grants, cached verification artifacts, and bridge publications are fail-closed after revocation or expiry. Rebuild and replay derive from immutable origin records; they do not restore revoked authority.

## Publication and already-disclosed copies

Publication/export is a separate operator action. Portable manifests omit source bodies, credentials, private absolute paths, and attachment bytes. Before public release, the operator must review source rights, privacy scope, generated prose, attachments, and any data already disclosed to a model or external node.

The Studio cannot claw back screenshots, copied text, downloaded exports, model-provider logs, recipient backups, or other copies that left local custody. Revocation limits future authorized use; it is not retroactive erasure.

## Release evidence boundary

Passing the security suite establishes the implemented local controls and the stated limits. It does not certify the operating system, FileVault, external providers, remote node retention, third-party backups, or legal compliance. Those remain separate operator and owner responsibilities.
