# Immutable occurrence and witness hardening

Board card: `MWP-011`. Evidence captured 2026-09-19
(America/Los_Angeles). Parser `hapa.codex-rollout-parser.v3` separates logical
occurrences, derived representations, and source witnesses without rewriting
the v1/v2 pilot evidence.

## Storage contract

- Exact provider files remain content-addressed private blobs.
- Logical occurrence identity prefers native payload IDs, call IDs, nested item
  IDs, context hashes, and task turn IDs; source order is the explicit fallback
  when the provider supplies no stable event key.
- `memory_occurrences` retains the immutable first-seen projection.
- `memory_occurrence_representations` appends parser-versioned text, structural
  metadata, redaction counts, and non-secret attachment descriptors.
- `memory_occurrence_witnesses` records every source line and raw-line digest.
- `memory_witness_representations` binds each witness to the exact derived
  representation it produced.
- Update/delete triggers protect all four layers. Import replay is idempotent;
  late exports add witnesses, new occurrences, and new representations.

Attachment descriptors retain block type, media type, safe name, availability,
and raw-block digest without copying URLs, file IDs, paths, or embedded bytes
into the normalized projection. Availability is one of
`embedded-in-raw-source`, `referenced-not-opened`, or `metadata-only`.

## Real-source v3 receipt

The same 97-message source used by `MWP-010` produced:

| Measure | v3 result |
| --- | ---: |
| Source-line witnesses | 2,747 |
| Unique logical occurrences | 2,525 |
| Repeated-source witnesses coalesced | 222 |
| Versioned representations | 2,718 |
| Witness-to-representation links | 2,747 |
| Source blobs / imports | 1 / 1 |

The different counts are intentional: repeated native events remain visible as
witnesses, while their logical occurrence is not duplicated; differing
observations of the same event can retain distinct representations. The source
blob digest remains
`0cde60c47ddf83fe7c3b250a28f0cec7f568664f90398e1bedb70f2068739fbf`.
Import ID is `memory-import-5767a29ab89631781dde4aff`; the captured v3 import
record digest is
`7400c942c36ee929e12a4cdfc5eede6c5c7a426dfb7df0026ccb489869c8b42e`.
Replay returned no failures and SQLite integrity returned `ok`.

## Adversarial and recovery fixtures

Seven focused tests cover:

- exact raw-byte preservation and credential-redacted projections;
- deterministic source order and native call-parent preservation;
- late import with one added event, one absent prior event, and one edited
  representation, while retaining both representation versions;
- repeat witnesses without duplicate logical decisions;
- Unicode code-point evidence selectors;
- embedded, referenced-not-opened, and metadata-only media states without
  leaking attachment source values into projections;
- append-only update/delete rejection, import idempotency, CLI parity, and
  deterministic replay including witness/representation link checks.

Deletion means "absent from this later provider export", not erasure. Coverage
records the count, bounded native IDs, and a missing-range reason while the
prior source, occurrence, representation, and witness remain intact.

## Remaining boundary

This hardens the Codex native format only. It does not claim binary attachment
custody, Gemini/Claude/ChatGPT parser support, semantic correctness, live RGB
execution, API/UI parity, or cross-node publication. Exact evidence conflict,
realm, timeline, and access-scope hardening continues in `MWP-012`.
