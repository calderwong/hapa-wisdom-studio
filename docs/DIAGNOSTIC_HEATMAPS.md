# Diagnostic heatmaps

The Story World Diagnostics dialog is a read-only, table-first projection over
the current manuscript hierarchy. It provides pacing, attention, emotion,
cognitive-load, voice, and continuity navigation without turning unlike
evidence classes into one quality score.

## Evidence classes

- **Pacing** displays deterministic mean sentence length as a source proxy. It
  does not claim reader speed, tension, or quality.
- **Attention** and **emotion** use exact reader-effect scopes. Author intent,
  attributed human response, and provider prediction remain separate states.
  Missing records are `not-measured`, never zero.
- **Cognitive load** displays a labeled mechanical text-complexity proxy based
  on lexical diversity and sentence length. It does not measure cognition,
  comprehension, accessibility, or effort.
- **Voice** counts only dialogue with human-confirmed speaker attribution and
  exact source overlap. It does not score prose voice or reader preference.
- **Continuity** displays sealed findings only where an exact continuity model
  covers the unit. Zero means “covered with no recorded finding,” not proof of
  continuity. Uncovered spans stay `not-measured`.

Each cell includes its value or explicit unknown state, confidence and its
basis, caveat, genre baseline when applicable, exact upstream IDs and digests,
and an integrity-checked jump to the source hierarchy unit.

## Genre baseline boundary

The projection binds the latest exact proposed Genre Contract for the current
manuscript version when one exists. Its genre family selects Studio-authored
navigation ranges for the two mechanical proxies. These ranges are not
research standards, population estimates, quality targets, or acceptance
criteria. The contract revision and digest stay visible in the response.

## UI states and recovery

The modal includes loading skeletons, authenticated error and retry, empty and
filtered-empty states, search, an evidence-state filter, a horizontally
scrollable semantic table, keyboard-native metric cells, a provenance detail
panel, and mobile viewport containment. Unknown cells use a neutral hatched
state rather than an empty color that could be mistaken for zero.

Opening a span re-fetches the manuscript and hierarchy, verifies project,
version, manuscript digest, manifest, projection digest, unit digest, and
offsets, and refuses approximate navigation when any binding is stale.

## API and authority

`GET /v1/projects/{projectId}/diagnostic-heatmaps` is authenticated and accepts
no query fields. It creates no analysis records and performs no manuscript,
accepted-head, canon, Story Object, provider, Avatar, or external mutation.
