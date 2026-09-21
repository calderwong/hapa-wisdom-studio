# Real-novel Card pilot

`scripts/run_wis127_real_novel_pilot.py` runs ten or more comparable,
deterministic Card cycles on one exact accepted novel version. It is deliberately
an operational acceptance tool, not a literary benchmark.

The runner refuses the default live database. Give it a consistent isolated
clone, an explicit project, one current Card, a source-snapshot digest, and a
recorded authorization identifier. It partitions the accepted source into
ordered, non-overlapping, word-balanced exact spans; runs the same Card once per
span; and seals one run, Card record, Experience event, proposed transaction,
and proposed editorial brief per cycle.

The JSON report contains only stable IDs, offsets, counts, timings, and digests.
It contains no manuscript body, project name, source path, credentials, provider
output, or model prompt. The runner proves that the source digest, manuscript
version count, accepted head, revision-head decisions, and Story Objects remain
unchanged. It does not decide or accept the generated proposals.

Example against a private isolated clone:

```sh
python3 scripts/run_wis127_real_novel_pilot.py \
  --db PRIVATE_CLONE.sqlite3 \
  --project PROJECT_ID \
  --card NAR-007 \
  --cycles 10 \
  --source-snapshot-sha256 SHA256 \
  --authorization-id AUTHORIZATION_ID \
  --authorized-by AUTHOR_ID \
  --source-kind operator-owned-real-novel \
  --data-classification PRIVATE_REAL \
  --source-revision GIT_COMMIT \
  --output PRIVATE_OR_BODY_FREE_REPORT.json
```

Operational proxy review may accept mechanics, privacy, recovery, and friction.
It must keep `genuineHumanAuthorReviewPerformed`, literary benefit, reader-effect
quality, and canon judgment unmeasured unless a person actually supplies that
separate evidence. Ten completed deterministic cycles do not certify NAR-007,
the selected model, the Studio, or the manuscript's quality.
