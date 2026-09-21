# UX-003 — unified Activity and recovery

Date: 2026-09-20/21 PDT  
Truth class: verified implementation plus isolated local browser fixture  
Production boundary: the live `:8812` evaluation runtime was not restarted or mutated by this work.

## Result

UX-003 is implemented against the existing readiness, provider, Avatar-executor,
and durable AI-job documents. The header now exposes one compact global Activity
control. Its native dialog keeps runtime truth and persisted job recovery in one
place without treating provider reachability, schema compatibility, canary
verification, Avatar execution, or literary quality as the same fact.

The implementation reuses `GET|POST /v1/projects/{projectId}/ai-jobs`, the
existing cancel/resume routes, `state.readiness`, provider-stage documents, and
the existing Avatar-executor status. It introduces no second job store or client
source of truth.

## Acceptance evidence

### Capability truth

- `web/index.html:36` adds the global Activity control and
  `web/index.html:858` adds the native dialog.
- `web/ai-jobs.js:104` renders configured, reachable, compatible, and verified
  as separate stages, reports capability-specific availability, and shows a
  real executable Avatar binding count only when the server returns one.
- Literary quality is explicitly `not measured by readiness`; an operational
  green state cannot be read as a quality judgment.
- On the isolated current-code server, the dialog visibly reported:
  `Local AI needs verification`, `3 of 10 provider-backed capabilities`,
  configured `Ready`, all later stages `Not checked`, `No verified executable
  binding`, and the unmeasured-quality label. This was fixture/runtime evidence,
  not a new provider verification.

### Run and recovery states

- `web/ai-jobs.js:51` maps queued, retry, running, partial, failed,
  cancel-requested, cancelled/acknowledged, completed, restarted, and stale-source
  states to distinct language and next-action guidance.
- Cancellation remains `Stop requested` until the worker acknowledges it;
  acknowledged cancellation reads `Stopped · saved work preserved`.
- Partial and failed work retain exact successful/failed counts and retry only
  through the existing checkpoint-preserving resume route.
- A stale manuscript binding is a blocking alert. It remains historical
  evidence and is not eligible for current-source acceptance.
- Provider/API loss is rendered inline with a retry action and is not relabeled
  as a failed generation.

### Persisted identity and scope

- `web/ai-jobs.js:274` renders the durable run ID, manuscript/source scope,
  elapsed time, last heartbeat, exact total/completed/failed unit counts,
  attempt number, affected unit IDs, leases, attempts, and checkpoints.
- Common UI submissions now bind the current manuscript version when available
  before using the existing idempotent submission API.
- A foreground CLI attempt against the isolated copied database created
  `ai-job-d2ed9dea5cfbc6cd96178d87`. Provider verification correctly blocked its
  semantic-distillation unit. The Activity dialog showed one failed exact unit,
  the persisted run ID, `msv-62d00c1c919b4b00`, elapsed/heartbeat, and
  `Resume exact work`, while claiming no provider or Avatar participation.
- A fresh page loaded exactly one persisted job and did not submit or duplicate
  work.

### Offline and storage-failure behavior

- With the provider configured but unverified, deterministic project browsing,
  manuscript editing fields, and the complete Studio remained usable; provider
  actions stayed specifically disabled.
- In the isolated browser fixture, the draft text
  `UX-003 unsaved outage proof — this text must survive a failed storage request.`
  was entered, the fixture server was stopped, and Import was invoked. The UI
  reported `Failed to fetch`, created no manuscript acceptance, and retained the
  full draft in the textarea.
- After the isolated server restarted, Refresh restored the durable job view and
  the same unsaved draft remained present. This proves storage failure blocks the
  write without erasing the local edit; it does not claim crash-proof browser
  persistence beyond the current page.

### Responsive/accessibility browser check

- The Activity control has a live, text-equivalent count and the dialog has a
  labeled heading and close control. The native modal supplies focus containment
  and returns focus on close.
- At a temporary `390×844` viewport, the runtime stages collapsed to two columns
  and the dialog remained within the viewport. Measured values were body
  `scrollWidth=375`, `clientWidth=375`; dialog `scrollWidth=320`,
  `clientWidth=320`, left `19`, right `356`, viewport `390`.
- The viewport override was reset after the check. Browser console warning/error
  log was empty.

## Verification

```text
node --check web/ai-jobs.js
python3 -m unittest tests.test_ai_job_ui tests.test_ai_job_surfaces tests.test_ai_jobs
Ran 18 tests in 2.394s — OK
git diff --check
```

The socket-backed tests ran outside the filesystem sandbox on loopback only.
The browser fixture used an online SQLite backup at
`/private/tmp/hapa-wisdom-ux003.YfZZe7/studio.sqlite3` and current uncommitted
source on `127.0.0.1:8815`; it did not write the live evaluation database.

## Files

- `web/index.html`
- `web/ai-jobs.js`
- `web/ai-jobs.css`
- `tests/test_ai_job_ui.py`

## Truth boundaries

This closes the shared status/recovery presentation card. It does not certify
literary quality, activate an Avatar, verify the configured provider, accept any
generated prose, modify canon/Card Experience, or deploy current source to the
live `:8812` process. Those actions keep their separate authority and evidence.
