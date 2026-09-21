# wis-138 — observable Avatar Council participants

Status: implemented and verified to synthetic lifecycle and browser evidence  
Implementation revision: `cc716614c192ea60b9412ba51e58a78edbb14b27`  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC  
Live truth: no production Avatar participated; live Registry/Hermes/oMLX
deployment is explicitly linked to successor `WFL-002`

## Acceptance mapping

1. **Observable participant seats — verified.** Every rendered seat exposes its
   Registry actor, separately named logical role and Card role, provider/model,
   capability/version, lifecycle status, duration, Tool Authority result,
   independent response seal, and bounded result or safe failure.
2. **Failures and dissent stay visible — verified.** One three-seat Council
   completed and sealed with visible score, action-kind, and guardrail-risk
   differences. A second Council retained two completed positions and one
   failed seat as `partial-visible-no-verdict`; partial results remained
   unaccepted and sealing failed closed.
3. **API, CLI, and UI share one projection — verified.** API and CLI list
   documents were byte-semantically equal after canonical JSON serialization,
   with matching digest
   `aab0a9ea855ad835df3aa3db8b1e3f21b10ff458448a233f8f7f919af0635055`.
   The Card Lab reads the same authenticated list/detail endpoints and rendered
   both persisted Councils without an alternate UI truth store.
4. **Three-Card maximum, sealing, authority, and role separation — verified.** A
   four-job Council was refused before write. The successful Council required
   three distinct Registry actors, three Card roles, distinct execution
   identities, unique response digests, valid executor replay, and valid Tool
   Authority. The fixture recorded 11 authority audits. Focused regressions
   cover duplicate actors/jobs, denied starts/creation/sealing, malformed
   results, head drift, replay, failure, timeout, recovery, and UI controls.
5. **Scoped residual and successor — explicit.** The original request for real
   Registry-backed participants is not manufactured from the synthetic
   lifecycle. `WFL-002` is the linked successor for a dedicated hardened Hermes
   profile bound to the currently qualified local oMLX route; `WFL-003` owns
   real evaluation/enhancement canaries. The independent solo Card path remains
   available and does not depend on this deployment.
6. **UI state, provenance, and recovery — verified.** Loading, completed,
   failed, partial/no-verdict, sealed, dissent, no-recovery-needed, and
   retry-eligible states are visible. The failure recovery panel preserves the
   original attempt, names the exact incomplete seat, accepts only already-
   recorded compatible replacement jobs, and states every forbidden mutation.

## Exact fixture receipt

`wis138-avatar-council-verification.json` is SHA-256
`df17ff643c921ddcef37af8b99be5947c6335b15e349aa768da4d1704d4f28bc`.
The isolated SQLite fixture is SHA-256
`c51140327d57d505d31e1555de3264362e7e17a4aee6da8522240341e33c5825`,
passed `integrity_check=ok` with no foreign-key findings, and contains two
Councils, one Council seal, four explicit bindings, and four executor jobs.

### Completed and sealed Council

- Council: `avatarcouncil-2f47224ecfdebe293b2d5c79`
- Projection digest:
  `0e2d9eedcc1c4d1ecec301e8491e5b1808a7b1d32caebbb16c5fc7c138d42521`
- Seal digest:
  `987e65736bcca7038bca0747ee839a65f5135f15c58014fb3fbed2df05fb77f7`
- Three of three seats completed as `verified-executed`; all three independent
  output seals were valid and unique; Council replay was valid.
- Primary, companion, and sentinel positions remained separately attributable.
  Dissent was reported across score, action kind, and guardrail risk; no
  preference or Creative Director decision was inferred.

### Failed and unsealed Council

- Council: `avatarcouncil-600136013bda248d30e91561`
- Projection digest:
  `c52a94496f5475495515f93bbdf081cd96c2d49363c07c9d4be711fc33fe60a8`
- Two of three seats completed; one remained visibly failed with an invalid/
  absent independent output seal.
- The two surviving positions remained visible as partial dissent evidence,
  `partialResultsAccepted=false`; the Council seal was absent and an attempted
  seal was refused.

The lifecycle is deliberately labeled
`synthetic-in-memory-hermes-lifecycle-no-listener-no-token`: it opened no
provider listener, used no credential or token, and performed no external call.
Its `verified-executed` labels prove fixture-contract execution only, not a live
Hermes agent.

## Browser evidence

The exact implementation revision ran against the isolated fixture at
`127.0.0.1:8827`, browser tab 20. Card Lab visibly rendered both expanded
Councils: six seat cards total, one visible failure card, distinct actor/role/
Card/provider/capability rows, durations, Tool Authority receipts, independent
seals, bounded results, full dissent, and the no-mutation boundary. The recovery
panel showed the failed attempt as retry-eligible and the completed Council as
no-recovery-needed. At the 1265-pixel viewport,
`body.scrollWidth == documentElement.clientWidth == 1265`; there was no
document-level horizontal overflow. The tab remains open for operator review.

The same screen correctly reports that the synthetic bindings are stored but
not freshly probed and therefore are `not participating` in the live runtime.
The roster's historical fixture execution evidence does not override that
current readiness state.

## Current installed-system boundary

Read-only health at the installed Studio on port 8800 reported:

- Registry credentials configured from file, but Registry endpoint 8737 offline;
- zero Avatar executor bindings, jobs, events, and outputs;
- Avatar participation `not-probed` and unavailable;
- no listener at the planned local Hermes/oMLX port 8001;
- the stale Ollama/Qwen 3.5 provider configured but unreachable and unverified.

No running Registry, Hermes, or oMLX process was discovered, and this card did
not create production credentials, bindings, profiles, listeners, or live-store
rows. This is the exact deployment residual routed to `WFL-002`, not an
ambiguous blocker on the observable Council implementation.

## Automated evidence

- `52` Avatar executor, Council, API/CLI, UI, recovery, and separation-of-duty
  tests passed in `15.731s`.
- Authenticated HTTP tests proved create/show/list/seal/replay and recovery
  routes match their CLI projections.
- JavaScript syntax checks passed for the roster and recovery modules; the
  receipt parsed as JSON; SQLite integrity and foreign-key checks passed; and
  `git diff --check` passed.

## Evidence and authority matrix

| Evidence class | Result |
| --- | --- |
| Council core/API/CLI/UI implemented | Yes |
| Synthetic fake-Hermes lifecycle executed | Yes |
| Successful independent three-seat seal | Yes |
| Failure/no-verdict path executed | Yes |
| Exact browser rendering verified | Yes |
| Production Registry/Hermes/oMLX Avatar execution | No — successor `WFL-002` |
| Genuine human literary review | No |
| Literary or reader-effect quality | Not measured |
| Accepted-head, canon, Story Object, Card Experience mutation | None |

WIS-138 closes the observable roster and fail-closed Council contract without
claiming the later deployment milestone. A real Avatar claim requires the
successor's current Registry identity, hardened profile attestation, exact oMLX
runtime/model binding, live lifecycle probe, sealed provider output, and
separately verified canaries.
