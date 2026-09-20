# Benchmark Results

## Verified

| Check | Result |
| --- | --- |
| Focused memory tests | 5/5 passed in 0.223s |
| Full repository regression | 935/935 passed in 229.420s |
| Post-change smoke | Passed with 160-card verified catalog |
| Synthetic import | 121/121 JSONL lines represented |
| Real Codex pilot | 414/414 JSONL lines represented |
| Exact Unicode selector | Emoji and combining-mark fixture passed |
| Append-only enforcement | Update and delete rejected |
| Recursive compaction | Two levels built with fan-in validation |
| Packet budget | 5,563 stored bytes under 8,000 |
| Replay after pilot | 414 occurrences, 1 capsule, 6 artifacts, 1 packet; zero digest failures |

## Not benchmarked

Live Red/Blue/Green inference, qualitative creative inheritance, long-duration
latency, large-corpus scale beyond the 414-occurrence pilot, and model-token
budget equivalence are not verified. The packet compiler measures UTF-8 bytes.
