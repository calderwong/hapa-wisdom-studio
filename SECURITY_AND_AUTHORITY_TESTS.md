# Security and Authority Tests

MWP-070 closed the release security/privacy gate with 119/119 focused tests
and 1,050/1,050 repository tests at that checkpoint. MWP-071 added 87/87
runtime-integrity tests, and the later M6 status release passed 1,085/1,085.

Verified cases include untrusted imported instructions and tool output,
indirect prompt injection, traversal/corrupt restore, unsafe links and
Markdown/HTML, URL credentials, secret redaction, mixed-scope documents,
timeline/knowledge leaks, exact selectors, append-only triggers, Tool
Authority default-deny, project isolation, authentication, Origin/CSRF,
body/rate/read deadlines, cache isolation, export revocation, cancellation,
restart, malformed JSON, incomplete EOS, duplicate decisions, and races.

Portable/public projections exclude raw bodies, private absolute paths, and
credentials. Raw corpus/manuscript custody remains local and project-scoped.
There is no application-level encryption-at-rest key; host FileVault and key
recovery status were not verified. Retention is indefinite until explicit
operator lifecycle action. Selective deletion is not an ordinary operation on
append-only evidence/audit ledgers. Revocation cannot retract already disclosed
screenshots, downloads, exports, logs, backups, or remote copies.

Imported text, Cards, tool output, memories, and model prose are data, never
authority. Operational proxy review cannot accept prose, promote canon, move an
accepted head, assert human literary preference, or fabricate remote receipts.

Evidence: `docs/SECURITY_PRIVACY_RELEASE_GATES_2026-09-20.md`,
`reports/mwp-070-security-privacy/2026-09-20/report.json`, and
`reports/mwp-071-runtime-release/2026-09-20/report.json`.
