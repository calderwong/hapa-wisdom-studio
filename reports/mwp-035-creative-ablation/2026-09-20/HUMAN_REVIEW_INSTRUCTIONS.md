# MWP-035 human literary review intake

Two different human reviewers must complete the two reviewer-specific JSON worksheets in `human-review-intake/`. Each worksheet embeds the still-blinded prose and causal chain beside its opaque output ID and score fields. It does not contain candidate, provider, model, condition, Card, or seed mappings.

Create the immutable-digest-bound blank worksheets from the sealed packet:

```bash
python3 -m scripts.prepare_mwp035_human_reviews \
  --directory reports/mwp-035-creative-ablation/2026-09-20
```

For every output, each reviewer must either:

- assign integer scores from 1 through 5 for all six frozen dimensions and add human-authored notes; or
- set `abstain` to `true`, leave every score `null`, and explain the uncertainty.

Before sealing, the reviewer must set all three attestation values to `true`, set `sealed` to `true`, provide a timezone-aware ISO-8601 `sealedAt` timestamp, and recompute `recordDigest`. The helper below can recompute the digest without changing any judgment:

```bash
python3 -c 'import json,sys; from hapa_wisdom_studio.creative_ablation import digest_json; p=sys.argv[1]; d=json.load(open(p)); d.pop("recordDigest",None); d["recordDigest"]=digest_json(d); open(p,"w").write(json.dumps(d,ensure_ascii=False,indent=2,sort_keys=True)+"\n")' human-review-intake/reviewer-a.json
```

Repeat for reviewer B. Then validate, seal, and only afterward unblind:

```bash
python3 -m scripts.seal_mwp035_human_reviews \
  --directory reports/mwp-035-creative-ablation/2026-09-20 \
  --review-a reports/mwp-035-creative-ablation/2026-09-20/human-review-intake/reviewer-a.json \
  --review-b reports/mwp-035-creative-ablation/2026-09-20/human-review-intake/reviewer-b.json
```

The command fails closed on incomplete coverage, invalid scores, duplicate seats, missing attestations, altered rubric/output digests, or pre-seal mapping drift. It creates a still-blinded public result and a mode-`0600` private unblinded aggregation. Neither result accepts prose, admits a model, mutates canon, or mutates memory; those remain separate MWP-036 human decisions.
