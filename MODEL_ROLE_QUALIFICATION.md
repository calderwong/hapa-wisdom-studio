# Model Role Qualification

## Selected architecture

The current Apple-Silicon primary is oMLX `0.7.0.dev2` with
`Jundot/Qwen3.8-Flash-Next-oQ4e-mtp` revision
`2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8`, exposed as
`omlx-local/qwen38-flash-next`. This replaces the legacy implication that
absent Qwen 3.5 through Ollama is the target architecture. Ollama remains an
independent comparison runtime and the owner of one qualified creative
candidate, not the primary Studio architecture.

## Red, Blue, and Green

The live database contains two complete RGB qualifications and six role
receipts. The current oMLX qualification is
`memory-rgb-qualification-57eb3899070f1dce880483df`; Red and Blue used
independent execution IDs over one frozen evidence snapshot, Green bound their
exact peer digests, and trusted code sealed the result. Outputs remain
candidate-only.

The combined oMLX provider qualification
`provider-qualification-1275a987b5236910c67775aa` passed reachability,
compatibility, exact target tokenization, RGB, Card/routing/distillation,
creative actor, and narrator contracts. A capability pass is never transitive
to another model or role.

## Multi-model evidence

- oMLX Qwen3.8 Flash Next: qualified instruction baseline and current Red/Blue/
  Green path.
- oMLX Qwen3.8 Flash Next Abliterated: creative candidate; bounded Card,
  distillation, answer, Storyboard, and Writer canaries passed on isolated port
  8001.
- LM Studio Qwen3.8 27B: Card/routing/distillation/answer/Storyboard passed;
  Writer failed and stays unavailable.
- LM Studio Gemma 4 E4B: Card/routing/distillation passed; answer, Storyboard,
  and Writer failed.
- Ollama MeroMero 26B: exact-revision full qualification passed and remains the
  measured latency-frontier creative comparison candidate.

The user-authorized simulated proxy admitted bounded operational roles but is
not genuine human literary evidence. No universal winner, voice-preservation
claim, or general literary-improvement claim exists. See
`docs/LOCAL_MODEL_MATRIX_2026-09-20.md`,
`reports/mwp-030-frozen-model-set/2026-09-20/frozen-model-set.md`, and
`reports/mwp-036-creative-admission/2026-09-20/README.md`.
