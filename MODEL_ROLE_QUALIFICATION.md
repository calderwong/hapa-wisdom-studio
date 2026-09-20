# Model Role Qualification

## Current state

Red, Blue, and Green passed one bounded live qualification for
**candidate-memory-role use**, not production, on 2026-09-20. The exact runtime
was Ollama `0.34.2` with model revision
`sha256:180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab`.
Qualification `memory-rgb-qualification-8bfdfa2201c7fda480de2e18` binds three
live receipts, a single frozen input snapshot, independent Red and Blue
execution IDs, and Green's exact peer references. Trusted code—not Green—sealed
the result. All outputs remain candidate-only.

The service's saved default selection still names absent `qwen3.5:27b`, so the
general Studio readiness document remains degraded until a later provider
configuration card changes that setting and runs the capability-specific
canaries. LM Studio exposes local models but still has no Studio adapter. Hapa
LLaDA was unavailable during this check, and Hermes has no Wisdom Studio
executor binding. This is one qualified triad on one evidence-bound workload,
not a multi-model or fleet-readiness claim.

## Qualification gate

A role becomes qualified only after its exact provider and immutable model
revision pass: schema compliance, exact-evidence citation, contradiction
handling, same-snapshot replay, latency/resource recording, prompt-injection
resistance, and role-specific quality thresholds. Red and Blue must run as
independent executions. Green must validate rather than merely echo them.

The MWP-013 gate covers live execution, immutable provenance, required
dimensions, independence, Green peer binding, and fail-closed behavior.
Broader latency/resource benchmarks, injection suites, and per-role quality
thresholds remain later board work; this file must not be read as evidence that
those later gates have passed.

Named creative inheritance checkpoints were not present in the audited local
model stores, so StyleTunes/Orion inheritance quality remains untested.
