# Model Role Qualification

## Current state

No Red, Blue, or Green role is qualified for production. The pilot artifacts
have distinct execution IDs but are explicitly `liveExecuted: false` and were
authored by the implementation agent.

The configured Ollama model is absent, so the Studio's provider canary is false.
LM Studio exposes several local Qwen and Gemma models, but the current Studio
has no LM Studio adapter. Hermes is running without a Wisdom Studio executor
binding. These facts block an honest live multi-model claim.

## Qualification gate

A role becomes qualified only after its exact provider and immutable model
revision pass: schema compliance, exact-evidence citation, contradiction
handling, same-snapshot replay, latency/resource recording, prompt-injection
resistance, and role-specific quality thresholds. Red and Blue must run as
independent executions. Green must validate rather than merely echo them.

Named creative inheritance checkpoints were not present in the audited local
model stores, so StyleTunes/Orion inheritance quality remains untested.
