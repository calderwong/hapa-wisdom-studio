# Implementation Status

This file is the concise human-readable projection of the executable status
ledger exposed by `hapa-wisdom memory m6-status` and
`GET /v1/memory/m6-status`. The machine publication verifies the digests of
its cited evidence and keeps implementation, runnable integration, live
execution, quality evidence, and remote-owner acknowledgement as separate
facts.

## Current milestone state

- M0 through M5 are implemented and closed on the Hapa board with versioned
  evidence: audit and safe integration, append-only memory and exact evidence,
  ownership and identity boundaries, local-model qualification and creative
  admission, UI/API/CLI operational surfaces, and a bounded resumable history
  pilot with an explicit expansion decision.
- M6 specialist contracts are implemented. The live NAR-007 Wisdom proposal
  has supporting and counterexample cases; the bounded curriculum is a
  candidate only. Timeline/canon review is implemented and replayed in a
  deterministic fixture, but was not executed against the live project because
  that project has no temporal model.
- M6 image and audio handoff contracts are implemented and runnable as local
  contract fixtures. Their registered owner route at port 8723 was unavailable
  during the evidence run, so no remote acknowledgement or generation exists.
- The Studio side of the video handoff is implemented, while the receiving
  video owner remains truth-labeled Phase 1 scaffold. Its port 8742 route was
  unavailable. Stub output is not model generation.
- The proposed consolidated Media Generation Node is a future proposal, not an
  implemented owner.
- Security/privacy gates and runtime-integrity gates are closed. MWP-072
  reconciles the consolidated documentation, node manifest, path-safe portable
  export, and recovery procedures. MWP-073 completed the final 1,090-test
  regression, leak scan, backup/restore, extracted-package launch, source versus
  deployment M6 parity, and operational proxy review. The full prompt's
  operational engineering scope is complete; literary/canon/media-quality
  outcomes remain explicitly unmeasured rather than blocking that closure.

## M6 truth matrix

| Capability | Implementation | Runnable integration | Live receipt | Quality evidence | Remote acknowledgement |
| --- | --- | --- | --- | --- | --- |
| Wisdom proposal mining | Implemented | Local read-only projection | Executed | Structural case diversity only | Not applicable |
| Timeline/canon review | Implemented | Deterministic fixture | Not tested live: no temporal model | Not tested live | Not applicable |
| Card curriculum proposal | Implemented | Local read-only projection | Executed, candidate only | Creative benefit not tested | Not applicable |
| Image draft handoff | Implemented | Local contract fixture | Blocked: owner unreachable | Not tested; no generation | Not tested; no owner ack |
| Audio draft handoff | Implemented | Local contract fixture | Blocked: owner unreachable | Not tested; no generation | Not tested; no owner ack |
| Video draft handoff | Scaffolded end-to-end | Local contract fixture | Blocked: owner unreachable | Not tested; no generation | Not tested; no owner ack |
| Consolidated Media Generation Node | Future proposal | Not runnable | Not tested | Not tested | Not tested |

## Evidence and authority boundary

- Specialist report: `reports/mwp-060-wisdom-specialists/2026-09-20/README.md`
- Specialist receipt: `reports/mwp-060-wisdom-specialists/2026-09-20/live-projection-summary.json`
- Media report: `reports/mwp-061-media-handoffs/2026-09-20/README.md`
- Media receipt: `reports/mwp-061-media-handoffs/2026-09-20/live-and-fixture-summary.json`
- Truth publication: `reports/mwp-062-m6-status/2026-09-20/m6-status.json`

Calder authorized Codex to proxy operational review. That proxy covers
machine-verifiable contract closure, evidence integrity, replay/recovery,
authority non-mutation, interface parity, security, and privacy checks. It does
not constitute genuine human literary acceptance, reader-effect evidence,
canon judgment, Card governance approval, media quality, creative benefit, or
remote-node acknowledgement. No prose, canon, accepted head, Card, or generated
media was promoted by M6.

Final release evidence is published at
`reports/mwp-073-final-release/2026-09-20/FINAL_STATUS.md` with a machine receipt
at `reports/mwp-073-final-release/2026-09-20/final-release.json`.

## Reproduce

```text
hapa-wisdom memory m6-status
GET /v1/memory/m6-status
python3 scripts/run_mwp062_m6_status.py
python3 -m unittest tests.test_m6_status
```

The M6 publication is deterministic and read-only. Regenerating it changes zero
database rows.
