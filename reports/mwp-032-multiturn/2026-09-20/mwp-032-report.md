# MWP-032 — Multi-turn actor and generated-recollection trials

Status: **PASS**

All three exact model revisions completed the same NAR-007-linked ten-turn plan and one evidence-linked recollection. Mechanical correctness passed before outputs were blinded; literary preference remains unmeasured.

| Candidate | Turns | Recollection | Duplicate dialogue | Repeated trigrams | Clichés | Uncertainty markers | Mean turn ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| `baseline-omlx-qwen38-flash-next` | 10/10 | pass | 4 | 299/1025 | 0 | 0 | 10709.3 |
| `creative-omlx-qwen38-flash-next-abliterated` | 10/10 | pass | 6 | 402/784 | 0 | 7 | 16184.3 |
| `creative-ollama-meromero-26b` | 10/10 | pass | 4 | 585/1372 | 0 | 0 | 8210.8 |

The diagnostics are preserved for blinded review; no ranking is inferred from them. Peak memory and queue timing were unavailable. Two rejected baseline recollection attempts are retained in a separate audit record; neither output was accepted.

Summary digest: `3a0d4947779ee09b8ed0924302d007db8a4a9cfa4e2167592dd99f85e812d66e`
Blind output digest: `d18e7b10d1d8a99938260f85c3b0cd978124c4744f94c003030cdead4af84433`
Private mapping digest: `e0fecc676b39c87ab1ed9ab1cdcf2d1234bd1d6b7157fd21f94e71d0302dced7`
