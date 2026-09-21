# WIS-099 — project agent telemetry

Date: 2026-09-20 PDT  
Truth class: verified implementation; automated integration and isolated local-browser evidence  
Human boundary: operational proxy inspection only; no result is genuine human literary judgment

## Result

WIS-099 is implemented as one read-only, project-scoped and body-free telemetry
projection shared by API, CLI, and the Activity UI. It reuses sealed Card-run
provenance, current Card Experience events, and provider readiness rather than
introducing a second execution or logging system.

The projection publishes provider/model identities, elapsed-duration availability,
slow-run count, Experience-recorded cost-to-gain, confidence calibration, recorded
regression, and an explicit `ready`, `slow`, `degraded`, `offline`, or `unavailable`
runtime state. Missing token receipts remain unavailable and are never inferred.

## Acceptance evidence

| Acceptance | Result | Evidence class |
| --- | --- | --- |
| No prompt/source secrets leak | The schema and report expose only opaque run IDs, provider/model IDs, counts, durations, Experience aggregates, and runtime readiness. Prompt bodies, source prose, provider responses, credentials, and absolute custody paths are omitted. Privacy tests additionally seed secret-like prompt/source/cost values and assert they do not appear in the serialized report. | Automated unit/API tests plus source inspection |
| Cost-to-gain is project scoped | The projection requires one existing project, queries both run and Experience records with that project ID, rejects unknown projects, and returns `costToGain.scope = project`. Cross-project and missing-project behavior is covered. Cost units are explicitly not currency. | Automated unit/API/CLI tests |
| Slow/offline/degraded states are visible | The backend normalizes readiness plus the published 5,000 ms duration threshold. The Activity panel renders the normalized state and slow count. A live isolated fixture visibly rendered `Degraded · 3 of 10 operations · 0 slow`; unit tests cover ready, slow, degraded, and offline projection states. | Automated tests plus live isolated browser fixture |

The API fails closed on all query fields, requires normal Studio authentication,
and returns 404 for a project outside the request scope. API and CLI use the same
projection and produce the same digest for the same stored/readiness state.

## Live UI verification

The isolated Studio fixture displayed the following under **Activity → Model cost,
latency and outcome telemetry**:

- `PROJECT-SCOPED · BODY-FREE` and `UNKNOWNS STAY UNKNOWN` orientation;
- degraded runtime with available-operation and slow-run counts;
- unavailable latency and tokens without manufactured numbers;
- unavailable project cost-to-gain with zero paired Experience observations;
- insufficient-sample calibration and unmeasured regression; and
- the plain boundary that technical metrics do not prove literary quality.

At a 390×844 viewport, all six metric cards rendered in one column. The Activity
dialog had zero horizontal overflow and the document had no positive horizontal
overflow. The temporary viewport override and isolated browser tab were removed
after verification.

## Ownership and failure behavior

Hapa Wisdom Studio remains the owner of the source records and local projection.
Hapa Telemetry Node is named as the optional ecosystem subscriber, not a runtime
dependency. The Studio therefore remains diagnosable if that node is absent or
offline. A telemetry read failure is isolated from durable job refresh: jobs still
render, the telemetry region states that data is unavailable, and a forced refresh
surfaces the error without exposing a body.

The projection is read-only and performs no model invocation, accepted-head or
canon mutation, external write, or Avatar-participation claim.

## Verification

```text
python3 -m unittest \
  tests.test_agent_telemetry tests.test_agent_telemetry_surfaces \
  tests.test_agent_telemetry_ui tests.test_ai_job_ui \
  tests.test_ai_job_surfaces tests.test_ai_jobs \
  tests.test_experience_store tests.test_experience_surfaces \
  tests.test_parallel_advocates tests.test_web_security tests.test_author_ui

Ran 73 tests in 18.971s — OK

node --check web/ai-jobs.js
python3 -m json.tool schemas/agent-telemetry-report.schema.json
python3 -m json.tool hapa-node.json
python3 -m py_compile hapa_wisdom_studio/agent_telemetry.py \
  hapa_wisdom_studio/server.py hapa_wisdom_studio/cli.py
git diff --check

All static checks passed.
```

## Contracts

- `docs/AGENT_TELEMETRY.md`
- `schemas/agent-telemetry-report.schema.json`
- `GET /v1/projects/{projectId}/agent-telemetry`
- `agent-telemetry PROJECT_ID`
- Activity dialog project telemetry region

## Remaining truth boundary

This card establishes technical observability and honest unknowns. It does not
claim that cost predicts literary value, that latency predicts writing quality,
or that calibration/regression aggregates are statistically representative before
the declared sample threshold. Qualified human literary evidence remains separate.

