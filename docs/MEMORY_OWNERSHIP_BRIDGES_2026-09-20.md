# Memory ownership bridges

This is the implementation and discovery receipt for `MWP-018`. It defines
the ownership boundary among Hapa Wisdom Studio, Second Brain, Agent Registry,
Overwatch, and Overwind without claiming an atomic cross-store write.

## Owner discovery

The current Hapa Node Map and each relevant owner surface were inspected before
the bridge contract was written.

| Owner | Verified observation | Authority retained by owner |
| --- | --- | --- |
| Hapa Wisdom Studio | This worktree is the local implementation runtime. | Memory occurrences, evidence capsules, candidate artifacts, structured perspective state, and the origin outbox. |
| Hapa Second Brain | The real owner was found at `$HAPA_SECOND_BRAIN_ROOT`. `second_brain.py health --deep` returned healthy/ready for app `world.hapa.second-brain` version `0.2.1`, with 80,176 items and a roughly 14.97 GB database. The loopback HTTP health probe returned no response. | Private raw text, full evidence, source lineage, and source-derived views. |
| Hapa Agent Registry | The installed owner root and its stable identity/runtime contracts were verified. `./hapa-agent-registry status` reported `Not running`. | Stable agent identity, runtime state, placement, capabilities, and avatar-job status. |
| Hapa Overwatch Kanban | The owner CLI and append route used by the full-prompt board are verified. | Tasks, cards, dependencies, status, and append-only board events. |
| Hapa Overwind | The Node Map identifies the publication owner, but this card did not qualify its service or credentials. | Acknowledged subscriber history; Redis and Elasticsearch remain rebuildable projections. |

The Node Map exposed a real discovery defect: its Second Brain path depended on
an unresolved environment variable and appeared absent even though the owner
database and CLI were present. The bridge map preserves both facts rather than
using the stale path as evidence of absence.

## Implemented contract

`hapa_wisdom_studio.memory_bridge.MemoryBridgeStore` adds three immutable
ledgers in the Studio database:

- `memory_bridge_outbox`: reference-only payloads, a per-bridge monotonic
  sequence, previous commit binding, deterministic origin commit ID, exact
  idempotency key, and request/payload/record digests;
- `memory_bridge_receipts`: one exact receiver receipt per outbox item, bound to
  the registered receiver node, origin commit, and payload digest;
- `memory_bridge_revocations`: one authority-bound local revocation per outbox
  item, without deleting history or inventing remote retraction.

Every table has update/delete denial triggers. The stable cursor is a derived
projection over the largest contiguous sequence that has an exact receiver
receipt. Receipt `2` cannot advance past missing receipt `1`. Replay validates
record digests, payload digests, the complete per-bridge commit chain, counts,
and every rebuilt cursor without external mutation.

Four profiles are registered:

1. `wisdom-to-second-brain-candidate` for candidate manifest references;
2. `wisdom-to-agent-registry-resolution` for identity-resolution requests;
3. `wisdom-to-overwatch-evidence` for board evidence references;
4. `wisdom-to-overwind-publication` for reviewed publication manifests.

The profiles define intake only. A Registry intake receipt does not mean an
identity was resolved. An Overwatch intake receipt does not move a card. An
Overwind publication becomes locally acknowledged only when its exact owner
receipt is recorded. An operator-attested owner receipt is clearly labeled and
is not cryptographic proof.

## Portable payload and transaction boundary

Bridge payloads contain an object type, opaque object ID, SHA-256 digest,
privacy scope, and bounded metadata. The validator rejects raw body/content/
text/prompt/response fields, credential-shaped values, absolute paths, and
oversized or unsupported values.

Only the local ledger append and its body-free Studio event share a SQLite
transaction. The following remain separate operations:

```text
Studio enqueue -> transport (not implemented) -> owner commit
              -> exact receiver receipt -> Studio receipt append
```

Therefore every outbox row states `externalMutationPerformed: false` and
`crossStoreAtomicityClaimed: false`. Delivery is intentionally
`deliveryImplemented: false` in the ownership map.

## CLI and schemas

The memory CLI exposes:

```text
memory bridge-map
memory bridge-enqueue REQUEST
memory bridge-ack REQUEST
memory bridge-revoke REQUEST
memory bridge-show OUTBOX_ID
memory bridge-cursor BRIDGE_ID
memory bridge-replay
```

Closed public contracts are registered in `hapa-node.json` for the ownership
map, outbox, receiver receipt, revocation, cursor, and replay documents.

## Verification boundary

The focused suite covers discovery truth, portable-reference rejection,
idempotent enqueue, conflicting key rejection, hash-chain linkage, append-only
triggers, exact receiver/payload binding, gap-safe cursors, publication gating,
revocation semantics, deterministic replay, schema registration, and CLI
access.

Verification on 2026-09-20:

- focused memory plus bridge suite: 30/30 passed;
- full repository regression suite: 962/962 passed in 256.809 seconds;
- `git diff --check`: clean.

No cross-node request was sent and no owner store was mutated by this card.
Actual transport, authentication, remote idempotency, owner-generated receipts,
and cryptographic receipt verification remain later integration work.
