# MWP-030 — Frozen instruction baseline and creative candidates

The M3 comparison is frozen to one exact NAR-007 packet and three locally
available artifacts. No model was downloaded.

## Frozen input

- Branch: `codex/memory-wisdom-v2-20260919`
- Base commit: `8c599b2db60490cef096501371adda813c80d615`
- Context Packet digest:
  `bf3b7b9c01e7f94878afd8fff78fb05f9b5360efdf43f60415cf6e1b529b3a82`
- Source digest:
  `a9a884f2579e63f4b02e14c333db77fa2e9d99d0c30014aa5b146e77d898bca6`
- Card: `NAR-007`, revision `cardrev-8b1b21f2c0984b6d`
- Prompt: `wisdom-card-protocol` `1.0.0`, digest
  `ea424d42983987253f9d3202b55b10266d7cde37d286ca93e586e10ae1507d3f`
- Sampler: temperature `0`, requested seed `0`, maximum output `1,400`
  tokens, no tools. The requested seed is recorded; cross-runtime bitwise
  determinism is not claimed.

## Candidates

1. Instruction baseline — oMLX `0.7.0.dev2`,
   `Jundot/Qwen3.8-Flash-Next-oQ4e-mtp`, revision
   `2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8`.
2. Creative 1 — oMLX `0.7.0.dev2`,
   `grant-ai/Qwen3.8-Flash-Next-Abliterated-MLX-4bit`, artifact digest
   `b8b27126c59780f36e6f861422e3915a26ce106fd079c2bc043d13c89fea038f`.
   The 114.09 GB checkpoint is installed; its isolated runtime is stopped
   between trials.
3. Creative 2 / independent runtime control — Ollama `0.34.2`,
   `G4-MeroMero-26B-A4B...Q4_K_M`, digest
   `180e47571b970974f7a29e1df9f621930669eda57b02a72f35cc84086c4cd3ab`.
   The 16 GB artifact is installed. It must be requalified on adapter `1.4.0`
   before M3 execution because its full qualification used adapter `1.3.3`.

`gpt-oss-120B` is `not_tested`: it is not present in either current local
inventory, and no storage, license, or operator review authorized a download.

This manifest freezes candidates; it does not claim literary superiority or
grant M3 admission. Identity/secret/timeline gates and blind evaluation remain
mandatory.
