# MWP-034 — Adjudication-bound narrator and NAR-007 enhancement

All three frozen candidates ran two live narrator calls on prompt revision `hapa-scene-narrator-proposal-v1.1`: a neutral composition and a NAR-007-guided enhancement. Every request used only the deterministic adjudicator's permitted public view and exact upstream actor-result/adjudication digests.

The enhancement binds the exact source digest, Card ID, Card-run digest, Card action evidence, preserve contract, and success contract. Each result supplies a complete cause → decision → immediate consequence → next-scene hook chain. All outputs remain inert proposals.

| Candidate | Neutral words / duration | Enhancement words / duration | Correctness |
|---|---:|---:|---|
| `baseline-omlx-qwen38-flash-next` | 71 / 24580 ms | 129 / 30400 ms | passed |
| `creative-omlx-qwen38-flash-next-abliterated` | 109 / 57209 ms | 116 / 38700 ms | passed |
| `creative-ollama-meromero-26b` | 106 / 14909 ms | 97 / 15939 ms | passed |

Attempt audit: the first Ollama enhancement was rejected for incomplete exact success-contract coverage. The contemporaneous v1 baseline pass was archived, the schema was tightened to closed numbered assessments, and all candidates were rerun consistently on v1.1. No rejected body was accepted.

Literary scoring and human review remain unperformed. No accepted prose, canon, character memory, or structured world state was changed.

Summary digest: `a2ddf71c31a50f4f5f39ffcdf78222eaa79ed88dce849506a0decb87cbaff1cb`
