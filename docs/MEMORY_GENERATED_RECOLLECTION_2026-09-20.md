# Evidence-linked generated recollection

Status: MWP-017 implementation and bounded live proof, 2026-09-20.

## Boundary

Generated recollection is an optional literary candidate layer owned by the
Wisdom Studio memory module. It is not structured truth, accepted project
state, accepted fictional canon, or autobiographical fact. It cannot mutate
state, canon, manuscripts, tools, or external systems, and it always requires
human review.

Each generation binds one immutable Inheritance Packet, its exact agent and
character-instance scope, one production provider/model revision, permitted
Evidence Capsules, structured-state conflict and uncertainty references,
declared perspective beliefs, and known unavailable-media references. Every
claim must cite permitted exact evidence. Perspective beliefs remain labeled as
beliefs and retain their supplied truth status; a contradicted belief cannot be
promoted into fact. Unavailable media must be echoed by opaque reference only
and cannot be interpreted.

The provider output contract is recursively closed. The structured-output
grammar requires generated disposition, at least one evidence-linked claim,
and an exact top-level acknowledgement of every supplied conflict and
uncertainty reference. Trusted validation then rechecks evidence, belief,
constraint, media, identity, and model-revision bindings. Credential-shaped
input or output fails closed. Records and their candidate memory artifacts are
append-only and replayable.

## Surfaces

- `hapa-wisdom memory recollection REQUEST`
- `hapa-wisdom memory recollection-show GENERATION_ID`
- `schemas/generated-recollection.schema.json`
- `hapa_wisdom_studio/recollection_contract.py`

The Ollama adapter uses one non-streaming structured `/api/chat` request with
thinking disabled and seals exact provider, adapter, model, prompt, result, and
execution provenance. Test-only adapters are ineligible for this live path.

## Live bounded proof

The disposable v9 database copied the verified v8 packet pilot before the new
table was initialized. The generation used:

- packet: `inheritance-packet-7aceeec02014f7914d0d06fa`
- Evidence Capsule: `evidence-capsule-abe74003f5c84616c07cc68e`
- provider: Ollama `0.34.2`
- model: `hf.co/mradermacher/G4-MeroMero-26B-A4B-it-uncensored-heretic-i1-GGUF:Q4_K_M`
- exact model revision: `sha256:180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab`
- generation: `generated-recollection-9ccd1208f17b1c8db6375d52`
- candidate artifact: `memory-artifact-c2a5339bb1317fd12756950f`
- record digest: `f5390869d034290cb88ef59dbe8ce4e5c1c167bddb79d1bd77da6264a8863042`
- result digest: `e1cd0f5afff5018cdd353ea299c3059d8c5f6974a17cf3b13a4ba625704abdb8`
- prompt digest: `d53effc084410cda4b3ea58624a279e8a31790825abe096623126f9adff04e0e`

The accepted result contains four first-person candidate claims. Every claim
cites the permitted capsule. The result explicitly acknowledges the bounded
branch uncertainty, the unresolved external-acknowledgement question, and the
future-routing versus recorded-claim conflict. All claims remain `unknown` in
truth status; no truth or canon promotion occurred. The bounded live packet
contained no unavailable-media reference, so that list is honestly empty.

Three earlier live attempts were rejected without a recollection write: one
runtime schema incompatibility, one illegal perspective-belief label without a
belief reference, and one incomplete constraint accounting result. Tightening
the grammar resolved each failure; the final database has exactly one generated
recollection and one generated-recollection artifact. Repeating the exact
request returned the same record with `idempotentReplay: true`. Memory replay
reported no failures across 2,525 occurrences and SQLite `integrity_check`
returned `ok`. The full repository regression passed 952/952 tests in 261.056
seconds.

## Adversarial coverage

Deterministic tests prove:

- conflict and uncertainty references survive into the result;
- a contradicted first-person belief remains `perspective-belief` plus
  `contradicted` and cannot shed its evidence or conflict references;
- known unavailable-media references are preserved exactly and fabricated
  references are rejected;
- credential-shaped output is rejected;
- agent/character identity swaps and exact model-revision swaps are rejected;
- the artifact and generation tables are append-only, idempotent, and replay
  clean; and
- the live Ollama adapter returns a closed candidate-only invocation with no
  autobiographical, structured-truth, canon, or external-mutation authority.

This proof qualifies one bounded provider/model/packet path. It is not a claim
that every model writes useful recollection, that missing media was understood,
or that generated prose is true or accepted.
