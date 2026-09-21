# Deterministic smoke receipt

`python3 -m hapa_wisdom_studio --db <path> smoke` runs the existing synthetic,
deterministic end-to-end workflow and returns
`hapa.wisdom-smoke-receipt.v1`.

The receipt contains:

- `ok` and a stable source/contract-bound `run_id`;
- start, completion and total duration;
- eight `steps_results`, each with duration, structured data, and a nullable
  machine-readable error;
- created task and artifact summaries;
- a top-level error list; and
- provenance for node/database/catalog identity and explicit zero provider,
  Avatar, accepted-head, canon, and external-write participation.

The legacy `checks` and `catalogImport` fields remain present for existing
consumers. No database path, catalog path, credential, manuscript body, or
provider response is emitted.

A failed step stops dependent work, returns the same receipt with `ok: false`,
and makes the CLI exit with code 1. The error identifies the failed step and
exception class without echoing a potentially private path or input body.

The portable contract is `schemas/smoke-receipt.schema.json`.

