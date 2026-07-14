# Novel-scale benchmark contract

The Hapa Wisdom Studio scale suite measures the local engineering path for
large writing projects without using private writing or pretending that a fast
fixture is literary intelligence. Hapa Wisdom Studio is the origin writer for
the report. Hapa Telemetry Node and Overwatch Node may consume the sealed
evidence, but this runner performs no external writeback.

## Official profiles

| Profile | Words | Chapters | Scenes | Representative edit |
| --- | ---: | ---: | ---: | --- |
| `novel-50k` | 50,000 | 25 | 500 | One same-length token in Scene 251 |
| `epic-150k` | 150,000 | 75 | 1,500 | One same-length token in Scene 751 |
| `serial-500k` | 500,000 | 250 | 5,000 | One same-length token in Scene 2,501 |

`hapa-synthetic-novel-generator/1.0.0` creates exact-size Markdown using only
deterministic indexed tokens, structural Chapter headings, and Scene breaks.
The edit preserves word and byte count. Every report records both source
digests, never source bodies. The classification is `SYNTHETIC_PUBLIC`; no
external corpus or real user material is read.

## Measured phases

Each profile runs in a fresh Python child with a new temporary SQLite database
and content-artifact root. The runner measures:

1. deterministic base-source generation;
2. database, project, and artifact-store setup;
3. full base manuscript import and hierarchy persistence;
4. immutable base content-artifact snapshot;
5. full hierarchy inspection and a middle-Scene query;
6. a full bounded semantic-distillation plan with no provider invocation;
7. deterministic one-token target generation;
8. target manuscript import and hierarchy persistence;
9. immutable target content-artifact snapshot plus digest replay;
10. full-scale radius-one incremental planning over the actual base and target
    hierarchy units; and
11. a separate five-Scene integration fixture that materially appends a
    zero-candidate baseline, edits one Scene, reseals two units, recomputes three
    units, replays the run and one batch, and performs read-only recovery.

The full-scale incremental phase uses a deterministic synthetic
replay-eligible prior-result manifest. It proves planner work and dependency
invalidation over 500–5,000 real parsed units, but it does not claim that
thousands of stored provider results were replayed. Actual append/reseal/replay
and recovery behavior is measured on the five-Scene fixture. The fixture calls
a local zero-candidate contract adapter; it performs no model, network, Avatar,
or semantic inference.

## Release budgets

Time budgets are seconds. They are portable release ceilings with substantial
headroom over the pinned evidence machine, not expected timings.

| Profile | Total | Generate each | Import each | Hierarchy query | Full plan | Incremental plan | Artifact each | Replay fixture |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `novel-50k` | 20 | 1 | 5 | 3 | 3 | 6 | 2 | 3 |
| `epic-150k` | 60 | 3 | 15 | 8 | 8 | 16 | 3 | 3 |
| `serial-500k` | 240 | 5 | 75 | 25 | 25 | 50 | 5 | 5 |

Database setup is capped at five seconds in every profile.

| Profile | Python allocation peak | Process peak RSS | Final database | Final artifacts | DB/source ratio | Artifact/source ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `novel-50k` | 256 MiB | 512 MiB | 32 MiB | 4 MiB | 24× | 2.1× |
| `epic-150k` | 512 MiB | 1,024 MiB | 96 MiB | 12 MiB | 24× | 2.1× |
| `serial-500k` | 1,024 MiB | 2,048 MiB | 320 MiB | 32 MiB | 24× | 2.1× |

Every profile also requires:

- at most three recomputed units;
- a work fraction no larger than `3 / sceneCount` and a reuse fraction no
  smaller than `1 - (3 / sceneCount)`;
- zero real-model invocations;
- zero accepted-head mutations; and
- valid, write-free representative replay and recovery.

## Pinned evidence: 2026-07-13

The body-free evidence was recorded on Darwin 25.2.0 arm64, Python 3.9.6,
SQLite 3.51.0, 32 logical CPUs, and reported 512 GiB physical memory metadata.

| Profile | Measured phase total | Base import | Full plan | Edit import | Incremental plan | Peak RSS | DB | Artifacts | Reused / recomputed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `novel-50k` | 4.366s | 0.951s | 0.648s | 0.944s | 0.734s | 130.6 MiB | 10.3 MiB | 1.1 MiB | 497 / 3 |
| `epic-150k` | 15.488s | 4.075s | 2.075s | 4.137s | 2.378s | 339.8 MiB | 29.5 MiB | 3.2 MiB | 1,497 / 3 |
| `serial-500k` | 84.320s | 28.803s | 7.679s | 29.435s | 8.693s | 931.0 MiB | 96.8 MiB | 10.6 MiB | 4,997 / 3 |

All 69 profile gates passed. Across the three reports, real-model invocations,
accepted-head mutations, canon mutations, and source bodies included were all
zero. The sealed suite digest is
`13275a701c45bdf5c019d20feab38ede81dd783b041be95b08c0e44605e04879`.

Evidence files:

- `benchmarks/novel-scale/2026-07-13/novel-scale-benchmark.json`
- `benchmarks/novel-scale/2026-07-13/novel-scale-benchmark.md`
- `schemas/novel-scale-benchmark-report.schema.json`

## Reproduce

```bash
python3 scripts/run_novel_benchmark.py --all \
  --output-dir benchmarks/novel-scale/latest \
  --enforce-budgets
```

Run one profile during development:

```bash
python3 scripts/run_novel_benchmark.py --profile novel-50k \
  --output-dir /tmp/hapa-novel-benchmark
```

The JSON and Markdown files are generated from the same digest-validated suite
document. The JSON report carries machine/profile metadata, source/workload
digests, every phase measurement, SQLite/WAL/page data, content-artifact bytes,
row counts, budget gates, ownership, authority, and limitations. Absolute work
paths, hostnames, usernames, manuscript bodies, exact quotes, and provider
results are excluded.

## Truthful limitations

- This is synthetic scale evidence, not a real-novel pilot.
- It does not measure semantic correctness, Card usefulness, prose quality,
  model latency, provider queuing, multi-user concurrency, or network behavior.
- Full-scale prior-result replay and current-version candidate resealing are not
  materialized; only the incremental planner is exercised at full scale.
- One timing sample per isolated profile is not a statistically powered
  performance distribution.
- `tracemalloc` sees Python allocations, while peak RSS is a process high-water
  mark that also includes interpreter/module overhead.
- SQLite allocation and elapsed time vary by machine, filesystem, thermal state,
  and concurrent load.

The next honest expansion is an approved real-novel pilot and, separately, a
public ground-truth corpus capable of testing semantic accuracy. Neither result
may be inferred from this suite.
