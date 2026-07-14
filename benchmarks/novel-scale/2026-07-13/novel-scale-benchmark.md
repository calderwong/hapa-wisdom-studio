# Hapa Wisdom Studio Novel-Scale Benchmark

Suite `hapa-novel-scale-benchmark/1.0.0` · digest `13275a701c45bdf5c019d20feab38ede81dd783b041be95b08c0e44605e04879`

This report is body-free and uses deterministic repository-generated synthetic material only. No real provider, model, Avatar, network service, canon mutation, or accepted-head mutation participated.

## Results

| Profile | Words | Scenes | Import base | Full plan | Edit import | Incremental plan | Reused / recomputed | Peak RSS | DB | Artifacts | Budget |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Standard 50k-word novel | 50,000 | 500 | 0.951s | 0.648s | 0.944s | 0.734s | 497 / 3 | 130.6 MiB | 10.3 MiB | 1.1 MiB | PASS |
| Long 150k-word novel | 150,000 | 1,500 | 4.075s | 2.075s | 4.137s | 2.378s | 1,497 / 3 | 339.8 MiB | 29.5 MiB | 3.2 MiB | PASS |
| Serial-scale 500k-word project | 500,000 | 5,000 | 28.803s | 7.679s | 29.435s | 8.693s | 4,997 / 3 | 931.0 MiB | 96.8 MiB | 10.6 MiB | PASS |

## Profile evidence

### Standard 50k-word novel

- Machine: Darwin 25.2.0 / arm64; Python 3.9.6; SQLite 3.51.0; 32 logical CPUs; physical memory metadata `549755813888` bytes.
- One middle-Scene edit affected unit ordinals `[250, 251, 252]`; 3 of 500 units recomputed (0.600000%).
- Full-scale prior-result boundary: `deterministic-synthetic-replay-eligible-manifest`; replay at scale `False`.
- Representative sealed fixture: replay valid `True`, recovery valid `True`, writes during replay/recovery `False`, real model calls `0`.
- Budget: PASS; 0 failed of 23 gates; measured phase total 4.366s.
- Profile report digest: `77a8b4226ed4330212770485d3d72bb34cfeca5a0a0e390754a8105e2df247ee`.

### Long 150k-word novel

- Machine: Darwin 25.2.0 / arm64; Python 3.9.6; SQLite 3.51.0; 32 logical CPUs; physical memory metadata `549755813888` bytes.
- One middle-Scene edit affected unit ordinals `[750, 751, 752]`; 3 of 1500 units recomputed (0.200000%).
- Full-scale prior-result boundary: `deterministic-synthetic-replay-eligible-manifest`; replay at scale `False`.
- Representative sealed fixture: replay valid `True`, recovery valid `True`, writes during replay/recovery `False`, real model calls `0`.
- Budget: PASS; 0 failed of 23 gates; measured phase total 15.488s.
- Profile report digest: `18f5dff904515ff3b4fd43302240e9ee8e5b5c2adcbec608c469146afdd8933f`.

### Serial-scale 500k-word project

- Machine: Darwin 25.2.0 / arm64; Python 3.9.6; SQLite 3.51.0; 32 logical CPUs; physical memory metadata `549755813888` bytes.
- One middle-Scene edit affected unit ordinals `[2500, 2501, 2502]`; 3 of 5000 units recomputed (0.060000%).
- Full-scale prior-result boundary: `deterministic-synthetic-replay-eligible-manifest`; replay at scale `False`.
- Representative sealed fixture: replay valid `True`, recovery valid `True`, writes during replay/recovery `False`, real model calls `0`.
- Budget: PASS; 0 failed of 23 gates; measured phase total 84.320s.
- Profile report digest: `96f3d4f97aa140d91d2534f0e280ff26f2bc218f7e0b066276c506df30667599`.

## Reproduction

```bash
python3 scripts/run_novel_benchmark.py --all --output-dir benchmarks/novel-scale/latest --enforce-budgets
```

Each profile runs in a fresh Python child with a temporary SQLite database and content-artifact root. Timing values are machine observations, not deterministic constants; source/workload digests make the workload identity reproducible.

## Limitations

- The scale corpus is deterministic synthetic text, not an approved real novel or serial.
- No real provider, model, Avatar, network service, or literary-quality evaluation is invoked.
- Full-scale incremental planning uses a deterministic synthetic prior-result manifest; actual sealed append, reseal, replay, and recovery are measured on a five-Scene integration fixture.
- Timing is one cold isolated process per profile, not a statistically powered multi-run distribution.
- tracemalloc measures Python allocations; process peak RSS includes interpreter and imported-module overhead and is a high-water mark.
- Filesystem, SQLite, Python, CPU scheduling, thermal state, and concurrent system load can change elapsed time and storage allocation.
- Passing these budgets establishes local engineering headroom only; it does not certify semantic accuracy, model latency, concurrency, multi-user behavior, or production capacity.

## Ownership

Hapa Wisdom Studio owns and writes this benchmark evidence. Hapa Telemetry Node and Overwatch Node are named subscribers only; this run performed no external writeback.
