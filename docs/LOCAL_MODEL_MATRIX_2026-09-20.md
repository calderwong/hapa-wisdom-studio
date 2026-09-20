# Local Model Matrix and Current Gates

This record replaces the legacy implication that Qwen 3.5 through Ollama is
the target architecture. The intended primary Apple-Silicon runtime is oMLX.
Ollama remains useful only as an independently implemented comparison runtime
and for the second installed creative candidate; it is not the selected
foundation for the current Studio configuration.

No row below is a literary-quality ranking. Model admission still requires the
frozen-packet, multi-seed, blinded M3 comparison and human review.

## Live exact-artifact results

| Runtime / exact checkpoint | Intended evidence role | Live result |
|---|---|---|
| oMLX `0.7.0.dev2` / `Jundot/Qwen3.8-Flash-Next-oQ4e-mtp` revision `2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8` | Primary instruction/reasoning baseline and current Blue candidate | Full combined provider qualification passed: reachability, compatibility, exact tokenizer, Red/Blue/Green independent executions, Card work, creative actor, and narrator. Qualification `provider-qualification-1275a987b5236910c67775aa`. The authorized seven-stage history pilot also passed all privacy, quality, resource, and runtime gates. |
| oMLX `0.7.0.dev2` / `grant-ai/Qwen3.8-Flash-Next-Abliterated-MLX-4bit`, artifact-manifest digest `b8b27126c59780f36e6f861422e3915a26ce106fd079c2bc043d13c89fea038f` | Creative candidate 1 | Card protocol/routing, semantic distillation, Card answers, Storyboard, and bounded Writer all passed on isolated port 8001. Probe `provider-probe-7ecb2744986648b1`. LM Studio could not load this `qwen4_exp` checkpoint, while oMLX did. The temporary port-8001 service was stopped after the test. |
| LM Studio `0.4.13+1` / `qwen/qwen3.8-27b`, artifact-manifest digest `622222dc0466cf52109607cd49666aadfd92948a37f70203b59433be6c689f50` | Alternate instruction/reasoning candidate | Card protocol/routing, semantic distillation, Card answers, and Storyboard passed. Bounded Writer failed its trusted contract and remains unavailable for this binding. Probe `provider-probe-c9280e5f36b6477a`. |
| LM Studio `0.4.13+1` / `google/gemma-4-e4b`, artifact-manifest digest `24301c57e0ba2e484fd2aa07c99ba2766dcddf6e2fbb6ecff4519767788a45ff` | Different-family Red candidate | Card protocol/routing and semantic distillation passed after loading with a 32K context. Card-answer outcome, Storyboard grammar, and Writer checks failed. Probe `provider-probe-71373efb44334287`. |
| Ollama `0.34.2` / `G4-MeroMero-26B-A4B-it...Q4_K_M`, digest `180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab` | Creative candidate 2 / independent runtime control | Earlier exact-revision full capability qualification passed. Qualification `provider-qualification-bd9c32e9e5ce721dc27823bb`. This preserves a second genuinely available creative candidate without making Ollama the Studio's primary architecture. |

## Adapter findings fixed in this slice

- Added first-class version-pinned oMLX and LM Studio adapters.
- Installed oMLX's exact pinned grammar dependencies without upgrading oMLX.
- Accepted LM Studio's schema JSON transport in `reasoning_content` only when
  the normal content field is empty; the original closed application contract
  is still validated after parsing.
- Projected `uniqueItems` out of LM Studio's generation grammar because its MLX
  compiler rejects that standard keyword; trusted validators still enforce the
  unmodified contract.

## Resolved gate map

- Calder selected `NAR-007 — Causal Chain Integrity`; MWP-022 and the dependent
  real-Card workflow are complete.
- Per-role provider/model bindings and exact checkpoint evidence exist. Red,
  Blue, and Green retain independent execution receipts even where a tested
  profile reuses one checkpoint.
- MWP-036 used the authorized operational-review proxy to admit only the
  engineering-qualified profile. This is not human literary-quality evidence.
- MWP-053 used the same narrow proxy boundary to keep corpus-scale expansion
  unauthorized. MWP-051 remains bounded and `expansionAuthorized=false`.
- Codex native-fidelity import and Hapa-native custody are implemented. Hermes,
  ChatGPT, Gemini, and Grok were inventoried under the user's transfer
  authorization, but their adapters remain explicitly `not-implemented`; no
  unsupported body was silently coerced or imported.
- MWP-072 reconciles manifests, exports, operator documentation, and recovery.
  MWP-073 is the sole remaining completion/deployment review.

No operational proxy result is relabeled as a genuine human literary verdict,
canon judgment, Card-governance decision, reader-effect result, or creative
benefit measurement.
