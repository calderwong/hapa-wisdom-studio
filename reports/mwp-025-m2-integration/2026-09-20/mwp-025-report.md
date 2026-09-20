# MWP-025 — Complete M2 Wisdom integration proof

Status: **passed**.

The human-selected `NAR-007` workflow completed a real end-to-end M2 slice:

- immutable manuscript `msv-62d00c1c919b4b00` reached the verified local
  oMLX/Qwen3.8 provider through a closed Context Packet;
- exact supporting Actuals survived source validation and became three sealed
  evidence anchors plus one counterevidence anchor;
- Card run `cardrun-16bb2db3487b48a2` produced inert proposal
  `proposal-365ec08283824d8a` without moving the accepted head or canon;
- Card Experience replay is deterministic and projection-identical;
- recovery changed zero ledger rows and repaired nothing;
- memory replay reported no failures across 2,525 occurrences;
- rebuild inputs and the portable manifest validate without writes;
- rollback remains append-invalidation plus replacement compilation and needs
  no destructive delete;
- an online SQLite backup restored with `integrity_check=ok` and matching
  project, manuscript, run, Card-run, proposal, and event counts;
- the full suite passed 1,005/1,005 tests in 269.841 seconds.

The live `/health` projection reports `provider-ready` for oMLX
`0.7.0.dev2`, adapter `1.4.0`, model `qwen38-flash-next` revision
`2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8`, with Card/routing,
distillation, Card-answer, storyboard, and bounded Writer canaries all current.

This completes M2 only. Creative-model admission, blind literary claims, full
history expansion, and final completion remain separately gated.
