# Wisdom Studio discovery and readiness

For the [CLI](../hapa_wisdom_studio/cli.py), use `python3 -m hapa_wisdom_studio --db PATH` with a disposable database for fixtures. The CLI opens local state. The [HTTP server](../hapa_wisdom_studio/server.py) separately protects capabilities and versioned routes with a bearer or a same-origin session. Browser writes require CSRF protection. See [interface details](../docs/API_CLI_UI.md) for workflow-specific coverage.

The checks below stop at inspection. Do not probe a provider, invoke a model, submit manuscripts or trigger deliveries for these checks. Use synthetic records and compare the same configuration across surfaces.

| Capability | API | CLI | UI | Data source | Auth | Verification | Status |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Identify the node | `GET /health` | `health` | [Studio](../web/index.html) loads independently | Node identity and version | Public HTTP health or local access | Compare the node ID and version. CLI output may include local state that health omits. | partial |
| Inspect capabilities | `GET /capabilities` | `capabilities` | Selected controls reflect supported operations | Service capability description | HTTP bearer or session, local CLI | Compare advertised operations with the corresponding command help. Feature presence alone leaves readiness open. | partial |
| Explain unavailable modes | `GET /v1/readiness` | `readiness` | AI readiness banner and mode notes | Provider readiness, registry and runtime bindings | HTTP bearer or session, local CLI | Compare the reason attached to an unavailable mode across views. Preserve unknown and disabled states. | partial |
| Inspect providers | `GET /v1/providers` | `providers list` | AI Provider Runtime panel | Configured provider registry | HTTP bearer or session, local CLI | Match provider IDs and reported availability. Listing a provider cannot confirm a successful inference. | partial |
