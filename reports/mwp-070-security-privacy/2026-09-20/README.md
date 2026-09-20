# MWP-070 — Security and privacy gates

MWP-070 passes. Imported writing, Cards, tool output, memories, and model prose remain untrusted data; none can grant authority or expand scope. Enforcement is structural and fail-closed rather than dependent on model obedience.

The focused security matrix passed 119/119 tests. It covers indirect injection, traversal and corrupt restore, unsafe Markdown/HTML, credential and secret leakage, mixed-scope documents, identity/knowledge timeline boundaries, tool authority, and cache/export revocation. The complete repository regression passed 1,050/1,050 tests in 267.956 seconds. `git diff --check` also passed.

The privacy documentation now states the real operational boundary without implying controls that do not exist:

- Raw corpus/manuscript custody is local and project-scoped; portable/public projections exclude raw bodies, private paths, and credentials.
- There is no application-level encryption-at-rest key. Host FileVault and recovery-key status are operator-unverified.
- Default retention is indefinite local retention until explicit operator lifecycle action.
- Selective deletion is not an ordinary supported operation for append-only evidence and audit ledgers.
- Local revocation does not rewrite historical evidence or prove remote retraction.
- Already-disclosed screenshots, downloads, exports, backups, logs, or copies cannot be clawed back.

The machine-readable receipt is [report.json](./report.json). The complete boundary is documented in [SECURITY_PRIVACY_RELEASE_GATES_2026-09-20.md](../../../docs/SECURITY_PRIVACY_RELEASE_GATES_2026-09-20.md).
