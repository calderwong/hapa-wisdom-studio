# MWP-043 — Inheritance Lab

## Outcome

The Wisdom Studio now has a dedicated Inheritance Lab with one authenticated,
closed read contract shared by the browser, API, and CLI:

- Browser: **Inheritance Lab** navigation space.
- API: `GET /v1/memory/inheritance-lab?packetId={packetId}`.
- CLI: `memory inheritance-lab [--packet-id PACKET_ID]`.

The Lab rebuilds its view from append-only inheritance packets, model-role
qualifications, and generated-recollection records. It performs no model call
and no write. Its projection digest is stable across reloads.

## Live frozen-packet comparison

The live Studio database contains one frozen inheritance packet and two
candidate-only recollections over that exact packet:

- previously recorded qualified MeroMero revision;
- newly recorded qualified oMLX Qwen 3.8 Flash Next revision
  `revision:2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8`.

Both samples pass every trusted-code check exposed by the Lab: exact source
packet, identity binding, candidate authority, evidence-linked claims, live
execution, pinned model revision, and no unauthorized mutation. The live
projection records **2 samples, 2 distinct hidden model revisions, and 2/2
correctness passes**.

## Blind and authority boundary

The Lab returns blind sample IDs and sample output separately from the model
qualification list. Model/provider fields and routeable generation, artifact,
and execution IDs are absent from each sample. Only custody digests and time
remain. The sample-to-model mapping is not present in the UI/API/CLI contract.

No genuine human literary review is bound to these two durable recollections.
The Lab therefore reports literary status as `not-tested` and explicitly keeps
human literary preference, voice preservation, and general literary
improvement unmeasured. The earlier user-authorized simulated proxy evaluation
is separate evidence and is not relabeled or attached to these samples.

## Evidence

- `live-projection-summary.json` — body-free live parity and custody receipt.
- `omlx-recollection-request.json` — exact second-model request.
- `provider-config.json` — credential-free pinned local runtime/model profile.
- `tests/test_inheritance_lab.py` — parity, auth, closed-query, blind-mapping,
  correctness, no-write, accessibility, schema, reload, and recovery coverage.

The live projection digest is
`6ba8d3aff84abed56af7194e7da32634c42683294ef71b1231a2ee0daeebcfaf`.
The projection-input digest is
`ab5e65a76f1647c1c19d53756e7e1b0c87160a7f22aba63c6bdd55d61c3ac0fc`.

## Verification

- Focused accessibility and Inheritance Lab matrix: 14/14 passed.
- Full repository suite: 1,068/1,068 passed in 263.184 seconds.
- Live authenticated API: 2 distinct hidden revisions, 2/2 correctness passes.
- Browser: navigation, all evidence classes, model-mapping boundary, and reload
  stability verified at `http://127.0.0.1:8812/`.
- Gitleaks no-git scan: no leaks found across 24.34 MB.
