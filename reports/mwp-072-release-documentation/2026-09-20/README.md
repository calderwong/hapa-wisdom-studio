# MWP-072 Release Documentation

This release pass reconciles the 13 required deliverable documents, the node
manifest, live evaluation endpoint, read-only memory doctor/audit/export,
rebuild prerequisites, rollback evidence, and operator procedures.

The machine receipt is `release-documentation.json`. It contains only relative
repository paths and body-free memory counts/digests. The underlying portable
manifest preserves opaque origin references while excluding raw/normalized
bodies, absolute custody paths, and credentials.

## Reproduce

```sh
python3 scripts/run_mwp072_release_documentation.py
python3 -m unittest tests.test_release_documentation
```

Operational review is proxied under Calder's authorization. This does not
claim genuine human literary acceptance, canon judgment, creative benefit, or
remote-owner acknowledgement.

## Verification

- 13/13 required documents present and digest-bound.
- Live `:8812/health` returned HTTP 200 and `ok=true`.
- SQLite integrity, replay, append-only triggers, portable export, rebuild
  prerequisites, and rollback verification passed with zero database writes.
- Focused release and M6 surface suite: 9/9 passed.
- Full repository regression: 1,089/1,089 passed in 265.389 seconds.
- Gitleaks: 14.19 MB scanned, no leaks found.
