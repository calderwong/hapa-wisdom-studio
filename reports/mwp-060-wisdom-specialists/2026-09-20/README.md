# MWP-060 — Evidence-backed Wisdom specialists

MWP-060 adds one read-only specialist workbench inside the existing Wisdom Cards space. It reuses the Card catalog and revision ledger, Card governance cases, Wisdom candidate ledger, temporal model owner, project/manuscript owner, and frozen Subdeck learning taxonomy. It does not create a competing truth store.

## Live result

- oMLX on Apple Silicon was selected and verified with `qwen38-flash-next`; configuration, reachability, compatibility, Card-protocol verification, and semantic-routing verification all reported ready in the live Studio.
- One NAR-007 Wisdom proposal was mined from an exact immutable Card revision and bound to one supporting case plus one counterexample case. The case-diversity gate passed.
- The live project has no temporal model, so its timeline/canon result is truthfully `not-executed-no-temporal-model`. The focused deterministic fixture creates a temporal owner, exercises the review, and verifies deterministic replay.
- A bounded three-Card curriculum proposal was generated from exact revisions: NAR-007, NAR-019, and NAR-024. It remains `candidate-curriculum-not-promoted`.
- Rebuilding the projection changed zero database rows. Source, catalog, canon, and accepted-head mutation flags are all false.

The compact body-free receipt is in `live-projection-summary.json`. The full projection can be regenerated through either:

```text
memory wisdom-specialists --project-id project-ecf6c252781d4360 --card-id NAR-007 --card-id NAR-019 --card-id NAR-024
GET /v1/memory/wisdom-specialists?projectId=project-ecf6c252781d4360&cardIds=NAR-007,NAR-019,NAR-024
```

## Review boundary

Calder explicitly authorized the agent to proxy operational review so evidence-backed workflow gates could advance. This report records that proxy and does not convert it into genuine human literary preference, reader-effect evidence, canon judgment, or Card governance approval. Those decisions remain separately labeled and promotion-gated.

## Verification

- Focused suite: 26 tests passed across specialist workbench, Wisdom candidate enforcement, memory surfaces, accessibility, API/CLI parity, authentication, closed queries, deterministic recovery, and temporal replay.
- Repository-wide regression: 1,075 tests passed in 268.321 seconds.
- Gitleaks directory scan: 24.39 MB scanned; no leaks found.
- Browser verification confirmed the live oMLX provider readiness states. The server is restarted after implementation so the new static workbench assets are served and inspected separately.

## Evidence identities

- Projection: `014a0e030941600ea1f220a7b7fab7d31c3884ea56c962e7c353ae0b526b5169`
- Recovery: `7123e30cf3d2827319d1a63b807e455a56e91b00dce578f32ce1e19fe804a52e`
- Candidate: `759bf536baa641a9c5a8a1f08c100249e2df8d0e33d2fdebca66b27bee78a635`
- Supporting case: `81e70a5d25d8e220370916f96782c353482ce9691059c6c45ff4699ca50143b5`
- Counterexample case: `e3ff708c983e52669717f3000f8ed3f06720e308803305b47831205b1e0992f5`
- Curriculum taxonomy: `ffaaaee56c2d0578c8a28df51df959974be319dab46516e08cfefa2eb9b6f55b`
