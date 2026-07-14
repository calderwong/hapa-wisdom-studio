# Reader-profile governance

`reader_profile_governance.py` adds consent, use, and calibration governance to
reader profiles without changing the reader-effect or blind-evaluation stores.
It treats every profile revision as a proposal. Creating or revising a profile
does not approve it for use; one exact revision needs an explicit human grant
for each named project purpose.

This layer records genre and cadence preferences, plus other narrative
preferences, only when each item has an explicit human source or is labeled as
an author-defined project goal. It does not infer preferences from behavior,
demographics, protected traits, proxies, model output, or Avatar identity.

## Exact upstream bindings

Every governance profile revision binds one immutable reader-effect audience
profile identity, revision, and record digest. That preserves the contexts,
signals, access needs, interpretive frames, and limitations defined by the
reader-effects domain.

A revision may also bind an exact blind-evaluation profile revision and payload
digest. The optional binding is checked against the append-only blind-review
store, including its closed payload and explicit human authorship. A project-use
grant for `blind-evaluation` fails closed unless this exact blind-evaluation
profile revision binding exists. The governance layer does not alter existing
blind-review packets, sessions, results, seals, or routes.

## Explicit preferences without stereotypes

Each genre, cadence, or other preference contains:

- a stable preference identifier;
- a bounded statement and applicability context;
- either `human-self-described` or `author-defined-project-goal` basis;
- the matching non-representative truth label;
- an explicit human source actor;
- the exact source statement and SHA-256 digest;
- one or more limitations.

There is no inferred basis. A self-description is labeled
`human-attributed-self-described-preference-not-representative-audience-truth`.
An author-defined target is labeled
`human-authored-project-preference-target-not-reader-fact`. Neither is
representative audience truth.

Every revision carries fixed non-stereotyping constraints: protected-trait
inference, demographic-proxy inference, stereotype generalization,
representative-audience claims, individual preference prediction, and
unattributed preference are all disabled. The closed contracts have no fields
for demographic segmentation or protected traits. Free-text content still
requires human review; the record cannot turn prose into a verified population
claim.

## Project-use grants and revocations

The use-decision stream is separate from profile history. Supported purposes
are `reader-effect-analysis`, `blind-evaluation`, `storyboard-review`, and
`rewrite-review`.

A grant binds the exact project, governance profile identity, profile revision,
profile record digest, and one purpose. It preserves the human decision
statement byte-for-byte with its digest. `require_project_use` returns a closed
proof only while that exact grant is active. A grant for one purpose or revision
never authorizes another.

A revocation appends a new decision that binds the exact grant ID and record
digest. It never deletes or rewrites the grant. Re-granting later requires
another explicit human action. Provider and Avatar actors are rejected for
profile revisions, preference sources, grants, revocations, calibration
participants, and calibration recorders. Typed model provenance cannot
fabricate human approval.

The proof means only that a human explicitly authorized a bounded project use.
It is not evidence that the profile is accurate, representative, or suitable
for any other purpose.

## Append-only calibration cases

Append-only calibration cases test named profile preferences against exact
manuscript evidence. Each case binds:

- an exact governance profile revision and digest;
- one or more preference IDs that exist in that revision;
- a case kind and bounded prompt;
- exact manuscript version, digest, Unicode offsets, quote, and quote digest;
- a human-authored expected outcome labeled as an expectation, not reader fact;
- an attributed human observed outcome, relation, confidence, uncertainty, and
  limitations;
- human participant, method, timestamp, response-record provenance, and its
  basis-specific truth label.

Calibration evidence is rejected if the quote does not match the immutable
manuscript bytes, the version crosses projects, a preference ID is unknown, or
the human attribution and truth label disagree. No provider or Avatar
calibration participant is accepted.

A correction uses `supersedesCaseId` plus the prior record digest. The older
case remains durable and replayable, while projections identify the later case
as effective. A case can be superseded only once, preventing silent forks or
competing corrections.

## Append, replay, and recovery

Profile revisions, use decisions, and calibration cases each form their own
immutable parent chain. Appends require the exact current parent ID and digest.
Idempotency keys are bound to request digests. Database triggers reject updates
and deletes for identities, revisions, decisions, and cases.

Reads reconstruct and validate every closed request, digest, relational column,
external profile binding, exact source quote, event payload, parent chain,
revocation, supersession, and authority boundary. Replay derives active grants
without a mutable approval pointer and marks superseded calibration cases while
retaining all history. Recovery replays every project profile and is read-only.

All records and events state no canon, manuscript, or accepted-head mutation.
Profiles do not promote themselves, calibration does not decide quality, and a
use grant does not accept prose.

## Integration hooks

Central UI, API, and CLI owners can integrate this layer without weakening the
contracts:

- `build_profile_request` and `ReaderProfileGovernanceStore.append_profile`
  create or revise a proposal.
- `build_use_decision_request` and `append_use_decision` append a human grant or
  revocation.
- `require_project_use(project_id, profile_id, revision_id, purpose)` is the
  mandatory fail-closed gate before a consumer uses a governed profile.
- `seal_calibration_evidence`, `build_calibration_request`, and
  `append_calibration_case` append exact calibration material.
- `get_profile`, `profile_history`, `list_profiles`, `list_use_decisions`, and
  `list_calibration_cases` expose bounded reads.
- `replay_profile` and `recover` provide deterministic integrity reports.

The nine Draft 2020-12 contracts live in
`schemas/reader-profile-governance*.json`,
`schemas/reader-profile-use-*.json`, and
`schemas/reader-profile-calibration-*.json`.

## Intentional limits

This layer does not recruit participants, determine audience membership,
measure population sentiment, infer protected traits, infer preference from
behavior, establish Avatar participation, accept provider simulation as human
calibration, rank prose, apply rewrites, or make canon decisions. It stores
explicit human-bounded inputs and durable governance evidence for later
human-controlled workflows.
