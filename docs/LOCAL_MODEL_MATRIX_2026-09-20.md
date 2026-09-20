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

## Clean gate map

### Immediate human input required

`MWP-022` requires a genuine human-selected Wisdom Card. The prompt explicitly
forbids the implementation agent from synthesizing that choice. Until a Card is
named, the real M2 Card workflow, MWP-025 integration proof, dependent M3 work,
and parts of M4 cannot complete.

### Engineering work owned by the implementation

- Add per-role provider/model bindings so Red, Blue, and Green can use different
  exact checkpoints rather than three independent executions of one checkpoint.
- Freeze the M3 packet and run the instruction baseline plus both creative
  candidates under the same seeds, prompts, and blinded review contract.
- Implement native-fidelity adapters for Hermes, ChatGPT, Gemini, and Grok.
  Transfer authorization is now present; parser fidelity is the remaining gap.
- Promote the tested provider config and feature-branch process to the live
  `:8812` Studio only after regression and smoke verification.

### Later explicit human gates

- MWP-036: creative-model admission after blinded evidence.
- MWP-053: scope/budget decision before any corpus-scale history expansion.
- MWP-073: final completion review.

The former private-history consent gate is resolved. MWP-051 is complete, but
its receipt deliberately keeps `expansionAuthorized=false`.
