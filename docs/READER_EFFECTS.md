# Reader-effect contracts

`reader_effects.py` is an isolated, proposal-only domain for recording what an
author intends a passage to do and comparing that intent with bounded,
attributed reader responses. It supports five target kinds: inference,
curiosity, emotion, orientation, and moral judgment.

This domain does not edit a manuscript, promote canon, move an accepted head,
or establish Avatar participation. Avatar participation is not established by
any reader-effect record. A later integration may display these records or
route approved work to another domain, but it must preserve these authority
boundaries.

## The central separation

An analysis has two different collections:

- `authorIntentTargets` states author intent and an intended reader response.
- `attributedReaderObservations` stores an attributed human response or a
  provider-model prediction with its own truth label.

They never collapse into a single “reader effect” claim. The computed
`observedVsIntendedComparisons` compares them without asserting that the system
knows a person's internal state. A comparison can be `aligned`, `divergent`,
`mixed-conflicting`, `uncertain`, or `unobserved`, and always includes explicit
uncertainty. Provider predictions are listed separately and never make a target
observed.

The truth boundary is deliberate: this is a comparison of author intent with
an attributed human response, not reader observation of a hidden mental state.
There is no empathy detection, no lie detection, no preference inference, and
no emotion-reading from behavior. In particular, behavioral material cannot be
used to establish emotion or moral judgment.

## Audience profiles

Audience profiles are project-bound, append-only, and versioned. A revision can
record explicit signals, reading contexts, relevant experience, access needs,
interpretive frames, and limitations. It cannot contain a preference field,
infer stereotypes, grant its own approval for project use, or stand in for an
individual reader.

Every analysis binds one exact audience-profile revision and record digest.
Every observation independently repeats that revision identifier. Updating a
profile appends a new immutable revision; it never changes the meaning of an
older analysis.

## Human response truth labels

Human material is truth-labeled and actor-attributed:

- `human-self-report` becomes
  `human-attributed-self-report-not-independently-verified`.
- `human-task-response` becomes
  `human-attributed-task-response-not-internal-state-proof`.
- `human-behavioral-observation` becomes
  `human-attributed-behavior-not-internal-state-proof`.

The response statement is preserved exactly and sealed with a SHA-256 digest.
Its participant, method, time, audience-profile revision, limitations,
confidence, and uncertainty reasons remain part of the immutable record. Human
observations never carry provider execution provenance.

## Provider predictions

A provider result is always
`provider-model-prediction-not-reader-observation`. It is not a human response
and is not reader observation. The default store fails closed if a request
contains one and no trusted verifier is configured.

An accepted provider prediction requires concrete provider, model, version,
invocation, and actor identifiers plus an exact trusted sealed attestation. The
attestation binds the project, manuscript version, analysis, observation,
response record and digest, audience-profile revision, genre-contract revision,
and the digest set of all cited evidence. A mismatched or partial attestation is
rejected. Replaying a stored record verifies the seal without invoking the
provider again.

Provider verification does not confer Avatar identity or participation.

## Source and genre bindings

Every analysis binds an exact manuscript version and content digest, a bounded
Unicode offset range, an immutable audience-profile revision, and an immutable
genre-contract revision. Each intent target references expectation identifiers
that must exist in that exact genre contract.

Evidence uses an exact manuscript source binding: project, manuscript version,
manuscript digest, Unicode offsets, quote, and quote digest. The stored text at
those offsets must equal the quote, and the range must be inside the analysis
scope. Links are bidirectionally exact: targets and observations list the same
evidence identifiers that the evidence records list in reverse. An
`intent-signal` cannot masquerade as response evidence, and a
`response-elicitor` must bind at least one observation.

Supported or conflicting intent requires exact evidence. An intent may instead
declare `insufficient-evidence`, but it must name an explicit evidence gap.

## Conflict and uncertainty

Observations may disagree, but conflict links must be reciprocal and local to
one target. The comparison preserves the human observation identifiers,
provider prediction identifiers, conflict identifiers, assessment, and maximum
declared uncertainty. This makes a split response visible without converting a
majority or model prediction into truth.

## Append, replay, and recovery

Audience-profile and analysis identities have immutable revision chains.
Appending requires the exact current parent revision and digest. Idempotency
keys are permanently bound to request digests. Database triggers reject update
or delete operations on identities and revisions.

Reads verify the closed record shape, request and record digests, relational
columns, parent chain, event binding, exact manuscript/profile/genre sources,
truth attestations, diagnostics, and proposal-only authority. Replay reports
the ordered immutable chain. Project recovery replays all profiles and analyses
and is explicitly read-only.

All records and events state that canon, manuscript, and accepted-head mutation
were not performed. Human review remains required, and promotion is not allowed
inside this domain.

## Integration hooks

The domain can be wired into a UI, API, or CLI without changing its contracts:

- Build and validate a profile with `build_audience_profile_request`, then call
  `ReaderEffectStore.append_audience_profile`.
- Build exact evidence with `seal_reader_effect_evidence`.
- Build and validate an analysis with `build_analysis_request`, then call
  `ReaderEffectStore.append_analysis`.
- Present `authorIntentTargets` and `attributedReaderObservations` in separate
  panes and render `observedVsIntendedComparisons` as a third, derived view.
- Use `get_*`, `*_history`, and `list_*` for reads; use `replay_*` and `recover`
  for integrity views.
- Inject `provider_observation_verifier` only at a trusted application boundary
  that can return the exact sealed attestation contract.

The seven closed Draft 2020-12 schemas live in `schemas/reader-effect-*.json`.
They cover audience-profile append, record, and replay; analysis append, record,
and replay; and read-only recovery.

## Intentional v1 limits

This module does not recruit readers, infer audience membership, aggregate a
population estimate, rank prose quality, rewrite text, or decide what should
become canon. It provides durable evidence and comparison records for those
later human-governed workflows. It also does not treat model simulation as
empirical readership, and it cannot be used as an empathy, emotion, preference,
or deception detector.
