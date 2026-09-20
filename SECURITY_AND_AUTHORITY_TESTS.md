# Security and Authority Tests

Verified automated cases cover content-addressed raw preservation, credential
redaction in derived text, exact selector validation, Unicode offsets,
append-only update/delete rejection, Green independence rules, bounded packet
compilation, and digest replay.

Authority defaults deny canon, accepted-head, and structured-state writes. The
memory module owns only its new tables and body-free event references. It does
not write Card, Story, project, Registry, provider-selection, or human-decision
tables.

Remaining security work includes broader secret-pattern coverage, encrypted raw
archive/key management, per-project access control, adversarial prompt-injection
qualification against live models, HTTP authentication/CSRF parity, cross-node
receipt verification, and retention/deletion policy for restricted raw blobs.
