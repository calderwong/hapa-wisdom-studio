# Local Provider Capability Qualification

This note records MWP-020 implementation and one bounded live qualification.
It is evidence for the listed capability contracts on one exact provider/model
artifact. It is not a claim that other models, fine-tunes, adapters, prompts,
or expired receipts inherit these results.

## Contract

`providers qualify PROVIDER MODEL --rgb-qualification ID` runs or verifies
seven separate capability boundaries:

1. provider reachability;
2. provider compatibility and exact model inventory;
3. trusted Red / Blue / Green qualification;
4. target-rendered exact chat token counting for context compilation;
5. Card protocol/routing, semantic distillation, Card answering, Storyboard,
   and bounded Writer canaries;
6. a closed creative-actor proposal; and
7. a narrator proposal bound to the exact sealed actor-result digest.

Every row reports one of `reachable`, `compatible`, `verified`, `failed`, or
`unavailable`. A pass in one row never enables another row. Synthetic fixtures
cannot enable a production provider. Actor and narrator outputs are proposals;
they perform no world adjudication, accepted-head mutation, canon mutation, or
external mutation.

The actor and narrator result contracts close all fields, bind execution,
scene, character instance, evidence IDs, constraints, and upstream actor
digest, and reject authority widening. The Ollama adapter records wall time and
runtime-reported prompt/generation counts and durations. Queue duration and
peak memory remain explicitly unavailable because this runtime response did
not report them.

The first combined live attempt correctly failed the actor row before model
execution because Ollama rejected an empty-enum JSON schema. The report exposed
`failed` for actor and `unavailable` for narrator rather than treating the
other canaries as transitive success. The adapter contract was narrowed so an
empty actor digest list uses a typed zero-length array without an empty enum.
Focused actor and narrator reruns then passed, followed by a clean full rerun.

## Live receipt

- Checked: `2026-09-20T04:41:53.750615Z`
- Provider: `ollama-local` / Ollama `0.34.2`
- Adapter: `ollama-native` `1.3.3`
- Model: `hf.co/mradermacher/G4-MeroMero-26B-A4B-it-uncensored-heretic-i1-GGUF:Q4_K_M`
- Model revision: `sha256:180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab`
- Qualification: `provider-qualification-bd9c32e9e5ce721dc27823bb`
- Report digest: `0f7e3fa2c1c99ca0d0d1b1b97d7893857628382fb676d0cc9bb2e906f27f1b71`
- State totals: 1 reachable, 1 compatible, 5 verified, 0 failed, 0 unavailable
- Overall trusted-code result: `verified: true`

Capability receipts:

| Capability | State | Receipt / result | Measured resource evidence |
|---|---|---|---|
| Reachability | reachable | `71b519dd67a45a70179f56a3e80e76eb78bffefff3e7c001bba99abbcf9c25b7` | Full provider probe 66,863 ms |
| Compatibility | compatible | `53995e7efbcaf2ac041fe87050c43b5935ff47fc952af72da65b878f020f6a9c` | Included in 66,863 ms probe |
| Red / Blue / Green | verified | RGB record `e8ffe022ce76db8b02628f6dc187b09bc0b145804f7bf49b0ad6564063e37f15` | Earlier role wall times are not exposed by the v1 aggregate and remain unavailable |
| Exact-token context | verified | `b52bd1e86548c3cdc1bcc89e05eaa702a41a8c56ad36f6a4fe49e9b78b343c16` | 43 exact rendered prompt tokens; 72 ms |
| Wisdom Card work | verified | `6f9740bd92db2fad7e4f128ca70029b58259a537380fd00b5bd932fb0e5e32a9` | Card/routing/distillation/answer/storyboard/writer suite included in 66,863 ms probe |
| Creative actor | verified | invocation `4ec98fa1094b37c0242eba8ebb12ec2c9552f924096f102ef1080382aa8e8582`; result `0dfb1e86af39a16c5c27f4bad223fe655078bee5402953ddb22c117a48d88f9e` | 3,427 ms; prompt 381 tokens; generated 258 tokens; runtime total 3,419,718,291 ns |
| Narrator | verified | invocation `e12858acc3efb34dc5925668191d7f8b05569576eaf7c1591b00057f5ca507df`; result `9e94ff26dcb1fc9f859768ed00d81ef872a5adb76291f8757435f593c2f12328` | 4,729 ms; prompt 442 tokens; generated 361 tokens; runtime total 4,724,135,042 ns |

The narrator receipt binds source actor result
`0dfb1e86af39a16c5c27f4bad223fe655078bee5402953ddb22c117a48d88f9e`.
The exact-token receipt binds chat-template digest
`0a52be69cda5ab8aeb627d6ff51a7b34c7d06afabb6b0f00cf8ee63df16a6315`.

## Surfaces and remaining boundaries

The operator surface is:

```text
hapa-wisdom --db RGB_DB providers qualify PROVIDER MODEL \
  --rgb-qualification RGB_QUALIFICATION_ID
```

The emitted machine-readable schema is
`hapa.local-provider-capability-qualification.v1`; scene requests and results
use `hapa.scene-role-canary-request.v1` and
`hapa.scene-role-canary-result.v1`. All three schemas are registered in
`hapa-node.json`.

This run did not alter the saved provider selection, accepted manuscript,
canon, project state, Registry identity, or external systems. It did not
benchmark literary quality or qualify additional creative checkpoints. Those
remain separate later-board gates.
