# Blind before/after evaluation

Wisdom Studio evaluates bounded revisions through a delayed-unblinding A/B
protocol. The protocol is an evidence gate for a proposal. It does not accept a
revision, change the accepted manuscript head, mutate canon, or establish that
an Avatar participated.

## Why the comparison is actually blind

Each session pins two manuscript versions and one immutable reader-profile
revision. The store uses a cryptographically random bit to assign the bounded
excerpts to opaque samples A and B. The reviewer packet contains the two sample
bodies, opaque sample IDs, the reader profile, and the scoring contract. It
does not contain manuscript version IDs, branch names, change summaries, Card
recommendations, Advocate preferences, or the baseline/candidate mapping.

The private mapping is hash sealed separately from the public session record.
It is revealed only after all required results exist. A packet remains blind
even after the session is sealed, so it can be reused for an independent audit.
This is application-surface blindness, not encryption from the local database
owner: an operator with direct SQLite access can inspect the private mapping.

The candidate may be an inert, unaccepted branch manuscript materialized by the
revision-diff store. Creating or sealing the blind session does not accept that
candidate or move the project head; this lets evaluation happen before the
author's separate Review Gate.

## Audience-matched roles

Every result is pinned to the session's exact reader-profile revision and must
explain the participant's audience match. Four immutable perspectives are
required:

- `primary`: the intended reader and promised experience;
- `companion`: a relevant secondary reader or genre expectation;
- `sentinel`: continuity, regression, safety, and preserve constraints;
- `holistic`: the combined reading experience and true tradeoffs.

A human participant cannot claim model provenance. The standard browser, HTTP,
and CLI surfaces currently accept human readers only. A caller-supplied
`verificationStatus: verified`, provider/model IDs, or invocation ID is
self-attestation and cannot establish that a model actually read the blind
packet. Provider-model submissions therefore fail closed until the server is
wired to a trusted sealed blind-reader invocation verifier.

The core has one injectable verifier seam for that future integration. A valid
attestation must be server-side, sealed, and bound exactly to the purpose,
project, session, role, invocation, provider, and model. Discovery, labels, or
a configured model alone are never participation, and provider-model
participation would still not establish Avatar identity. The candidate's author
or generator cannot submit its own evaluation. If one evaluator covers several
reader roles, the final seal exposes that combined-role arrangement.

## Grounding and scale

Each role scores both samples from 0–4 on goal fit, clarity, engagement,
continuity, and voice preservation. Evidence quotes must match the exact pinned
sample bytes at exact offsets and digests. Fabricated or stale evidence fails
closed before a result is stored.

Samples are capped at 120,000 characters. Larger manuscripts require explicit
baseline and candidate ranges, keeping evaluation modular and suitable for
novel-scale projects rather than sending an entire novel through every reader.

## Append-only records

Reader-profile revisions, randomized sessions, role results, and unblinding
seals are append-only. Session state is derived as `collecting`,
`ready-to-seal`, or `sealed`; no session row is rewritten. Replay verifies the
public record, private mapping, exact manuscript excerpts, role result digests,
and final seal.

The final outcome is one of `candidate-preferred`, `baseline-preferred`, `tie`,
or `no-consensus`. It is evaluation evidence only. A separate explicit human
decision is still required before any accepted-head change.

## UI, API, and CLI surfaces

The `Blind Review` Studio space creates or revises a reader profile, selects two
project-owned manuscript versions and an optional bounded range, runs the four
opaque reader-role forms, and exposes the mapping and outcome only after an
explicit seal confirmation. The browser submits human participants only. It
does not render provider/model fields because typed IDs cannot prove an
invocation.

The authenticated HTTP and JSON CLI surfaces call the same closed request
helpers:

| Purpose | HTTP | CLI |
| --- | --- | --- |
| Create a profile | `POST /v1/projects/{projectId}/reader-profiles` | `blind-evaluation profile-create PROJECT_ID REQUEST` |
| List/show profiles | `GET /v1/projects/{projectId}/reader-profiles[/{profileId}]` | `blind-evaluation profile-list PROJECT_ID` / `profile-show PROJECT_ID PROFILE_ID` |
| Append a profile revision | `POST /v1/projects/{projectId}/reader-profiles/{profileId}/revisions` | `blind-evaluation profile-revise PROJECT_ID PROFILE_ID REQUEST` |
| Create/list/show a session | `POST|GET /v1/projects/{projectId}/blind-evaluations` and `GET .../{sessionId}` | `blind-evaluation session-create|session-list|session-show ...` |
| Read the opaque packet | `GET .../blind-evaluations/{sessionId}/packet` | `blind-evaluation packet PROJECT_ID SESSION_ID` |
| Submit one role result | `POST .../blind-evaluations/{sessionId}/results` | `blind-evaluation result-submit PROJECT_ID SESSION_ID REQUEST` |
| Seal and unblind | `POST .../blind-evaluations/{sessionId}/seal` | `blind-evaluation seal PROJECT_ID SESSION_ID REQUEST` |
| Deterministically replay | `POST .../blind-evaluations/{sessionId}/replay` with `{}` | `blind-evaluation replay PROJECT_ID SESSION_ID` |

Unknown request fields, query fields, GET bodies, malformed JSON, cross-project
IDs, stale profile parents, duplicate role results, and premature sealing fail
closed with structured `blind_evaluation_*` errors. Before sealing, session,
list, and packet responses omit both version IDs, branch names, change
summaries, Card/Advocate preferences, stored results, and the A/B mapping.
Version IDs necessarily appear in the author-only session-creation request;
they are not echoed in any pre-seal read response.

Creating, submitting, sealing, and replaying are all evaluation-plane actions.
They create no manuscript version, do not change the project's accepted head,
do not write canon, and do not apply a rewrite.

## Contracts

- `schemas/reader-profile.schema.json`
- `schemas/blind-evaluation-session.schema.json`
- `schemas/blind-evaluation-packet.schema.json`
- `schemas/blind-evaluation-result.schema.json`
- `schemas/blind-evaluation-seal.schema.json`
- `schemas/blind-evaluation-replay.schema.json`

The implementation is in `hapa_wisdom_studio/blind_evaluation.py`; shared
surface validation lives in `hapa_wisdom_studio/blind_evaluation_surfaces.py`.
Failure, grounding, randomization, append-only, scale, trusted-participation,
surface parity, pre-seal secrecy, and no-mutation behavior are covered by
`tests/test_blind_evaluation.py` and
`tests/test_blind_evaluation_surfaces.py`.
