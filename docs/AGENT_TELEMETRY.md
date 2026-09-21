# Agent telemetry

Hapa Wisdom Studio publishes a read-only, project-scoped telemetry projection for
sealed Card executions and current Card Experience outcomes. The projection is
for operational diagnosis; it is not a literary-quality score and it grants no
mutation authority.

## Surfaces

- API: `GET /v1/projects/{projectId}/agent-telemetry`
- CLI: `python3 -m hapa_wisdom_studio.cli --db <path> agent-telemetry <projectId>`
- UI: **Activity → Model cost, latency and outcome telemetry**
- Schema: `schemas/agent-telemetry-report.schema.json`

The API accepts no query fields. API and CLI use the same projection function and
produce the same digest for the same stored project state and runtime readiness.

## Measures and explicit unknowns

The report exposes:

- provider and model identifiers from sealed Card-run provenance;
- elapsed duration only when trusted start and completion timestamps exist;
- slow execution counts at the published 5,000 ms threshold;
- project-scoped cost and realized-gain aggregates from current Experience events;
- confidence-to-intervention calibration and explicit minimum sample size;
- recorded regression counts and rate; and
- runtime `ready`, `slow`, `degraded`, `offline`, or `unavailable` state.

Token counts remain `unavailable` because sealed Card-run provenance does not
currently persist a runtime token receipt. The projection does not infer counts.
Recorded cost units are not represented as currency.

## Privacy and authority boundary

The projection never includes prompt bodies, source prose, provider responses,
credentials, or absolute custody paths. It is body-free and read-only. Reading it
does not invoke a model, accept prose, move the accepted manuscript head, mutate
canon, write an external system, or prove Avatar participation.

Technical latency, calibration, regression, and cost-to-gain signals do not prove
literary quality. That claim remains unmeasured without qualified human evidence.

## Ownership

Hapa Wisdom Studio owns the underlying run and Experience records and the local
projection. Hapa Telemetry Node is the ecosystem telemetry owner and may subscribe
to this body-free contract. It is not a runtime dependency: Studio reads remain
available when that node is absent or offline, and no writeback occurs.

