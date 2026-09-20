# Exact-token Inheritance Packet — 2026-09-20

## Implemented boundary

The Memory store now compiles `hapa.inheritance-packet.v1` from a current
recursive-memory root and its exact structured-state binding. The packet keeps
the following first-class rather than hiding them in prose:

- immutable agent identity, branch-scoped character instance, and compiler
  execution;
- exact provider model revision and chat-template digest;
- realm, timeline, knowledge cutoff, canon snapshot, and policy scope;
- structured state, candidate memory root, selected detail nodes, goals, open
  loops, protected traits, voice exemplar references, omissions, and
  provenance;
- system instructions, schema definitions, tool descriptions, and separate
  output, reasoning, and tool-continuation reserves.

The packet is orientation-only. Tool descriptions do not grant tool authority,
and the record explicitly denies structured-state, accepted-project-state,
canon, manuscript, and external-publication mutation.

## Exact counting

The Ollama adapter binds the selected model to the runtime's concrete model
digest, reads the model's current chat template, and runs a bounded one-token
`/api/chat` measurement. Ollama's returned `prompt_eval_count` is the prompt
count after the target runtime renders that actual template. The receipt seals:

- provider and adapter revisions;
- model ID and exact model digest;
- chat-template digest;
- exact prompt count and exact message digest;
- live-versus-synthetic truth status.

The installed Ollama does not expose a standalone tokenize endpoint, so the
compiler does not pretend an offline approximation is exact. If the provider
cannot return the count, the model revision differs, or the template is
unavailable, compilation fails closed.

Tests use a visibly synthetic code-point tokenizer. Its receipts are marked
`synthetic-test`, `liveExecuted: false`, and `productionEligible: false`; they
cannot certify a live model.

## Budget behavior

Required identity, scope, structured state, root, schema/tool definitions, and
reserves are counted first. If they do not fit, compilation returns
`budget_insufficient` and writes no packet. Optional memory nodes are tried in
caller priority order against the complete re-rendered chat prompt. A node that
does not fit is omitted as one intact object with its candidate token count and
reason. Arbitrary JSON truncation, severed evidence IDs, and silent reserve
erosion are forbidden.

The compiler also rejects stale roots/details, cross-scope nodes,
credential-shaped packet material, identity conflation, structured-state
drift, and selected nodes outside root coverage.

## Live bounded pilot

The ignored pilot database is
`reports/memory-wisdom/2026-09-19T181302-0700/memory-97-message-packet-v8.sqlite3`.
It uses the current MWP-015 root and the exact live model revision already
qualified for candidate memory-role use.

- Packet: `inheritance-packet-7aceeec02014f7914d0d06fa`
- Record digest: `72515e8d1a9f4fa1c1e5174664e35483529a8448f61864078ad6f9fcbfad594e`
- Provider: Ollama `0.34.2`
- Model revision: `sha256:180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab`
- Chat-template digest: `0a52be69cda5ab8aeb627d6ff51a7b34c7d06afabb6b0f00cf8ee63df16a6315`
- Exact rendered prompt: 4,171 tokens
- Output reserve: 1,024 tokens
- Reasoning reserve: 512 tokens
- Tool-continuation reserve: 256 tokens
- Total committed: 5,963 of 8,192 tokens
- Remaining: 2,229 tokens
- Optional epoch nodes included: 2 of 2
- Silent truncation: false
- Replay: clean
- SQLite integrity: `ok`

This certifies one exact local model/template packet compilation. It does not
certify other models, tokenizer revisions, packet sizes, semantic recall, or a
production-wide default selection. The Studio's separately observed stale
saved default remains outside this packet's claim.

## Public contracts and CLI

- `schemas/inheritance-packet.schema.json`
- `memory inheritance-packet REQUEST_JSON`
- `memory inheritance-packet-show PACKET_ID`

HTTP/UI parity and automatic job scheduling remain later board work.
