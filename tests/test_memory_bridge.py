from __future__ import annotations

import io
import hashlib
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.memory_bridge import (
    BRIDGE_PROFILES,
    MemoryBridgeError,
    MemoryBridgeStore,
    ownership_map,
)


class MemoryBridgeStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.db_path = self.root / "bridge.sqlite3"
        self.db = Database(self.db_path)
        self.store = MemoryBridgeStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temporary.cleanup()

    def enqueue_request(
        self,
        key: str,
        *,
        bridge_id: str = "wisdom-to-second-brain-candidate",
        digest: str = "a" * 64,
        metadata: dict | None = None,
    ) -> dict:
        return {
            "schemaVersion": "hapa.memory-bridge-enqueue-request.v1",
            "bridgeId": bridge_id,
            "idempotencyKey": key,
            "projectId": "project-memory-wisdom-v2",
            "objectRef": {
                "objectType": "generated-recollection",
                "objectId": f"object-{key}",
                "objectDigest": digest,
                "privacyScope": "private-reference",
                "metadata": metadata or {"capsuleCount": 2, "candidateOnly": True},
            },
            "actorId": "system:memory-bridge-test",
        }

    @staticmethod
    def acknowledgement(outbox: dict, suffix: str = "one") -> dict:
        return {
            "schemaVersion": "hapa.memory-bridge-ack-request.v1",
            "outboxId": outbox["outboxId"],
            "receiverReceipt": {
                "schemaVersion": "hapa.owner-receiver-receipt.v1",
                "receiverReceiptId": f"owner-receipt-{suffix}",
                "receiverNodeId": outbox["receiverNodeId"],
                "receiverCommitId": f"owner-commit-{suffix}",
                "acceptedPayloadDigest": outbox["payloadDigest"],
                "recordedAt": "2026-09-20T04:00:00Z",
                "proofType": "owner-cli-receipt",
            },
            "actorId": "operator:test",
        }

    def test_discovered_ownership_map_keeps_real_owner_boundaries_explicit(self) -> None:
        document = ownership_map()
        statuses = {node["nodeId"]: node["observedStatus"] for node in document["nodes"]}
        self.assertEqual("owner-cli-healthy-http-offline", statuses["hapa-second-brain"])
        self.assertEqual("installed-owner-runtime-offline", statuses["hapa-agent-registry-node"])
        self.assertIn("unresolved environment path", document["nodeMapFinding"])
        self.assertFalse(any(item["deliveryImplemented"] for item in document["bridges"]))
        self.assertIn("no cross-store atomic write", document["transactionBoundary"])

    def test_enqueue_is_hash_chained_append_only_and_idempotent(self) -> None:
        first = self.store.enqueue(self.enqueue_request("candidate-one"))
        repeated = self.store.enqueue(self.enqueue_request("candidate-one"))
        second = self.store.enqueue(self.enqueue_request("candidate-two", digest="b" * 64))
        self.assertFalse(first["idempotentReplay"])
        self.assertTrue(repeated["idempotentReplay"])
        self.assertEqual(first["outbox"]["recordDigest"], repeated["outbox"]["recordDigest"])
        self.assertEqual(1, first["outbox"]["originSequence"])
        self.assertEqual(2, second["outbox"]["originSequence"])
        self.assertEqual(first["outbox"]["originCommitId"], second["outbox"]["previousOriginCommitId"])
        self.assertFalse(first["outbox"]["externalMutationPerformed"])
        self.assertFalse(first["outbox"]["crossStoreAtomicityClaimed"])
        with self.assertRaisesRegex(Exception, "append-only"):
            self.db.connection.execute("UPDATE memory_bridge_outbox SET bridge_id='drift'")

    def test_idempotency_key_reuse_with_drift_fails_closed(self) -> None:
        self.store.enqueue(self.enqueue_request("same-key"))
        with self.assertRaises(MemoryBridgeError) as caught:
            self.store.enqueue(self.enqueue_request("same-key", digest="c" * 64))
        self.assertEqual("memory_bridge_idempotency_conflict", caught.exception.code)

    def test_portable_reference_rejects_private_body_absolute_path_and_secret(self) -> None:
        for metadata in (
            {"body": "private prose"},
            {"locator": "/Users/example/private.txt"},
            {"hint": "api_key=not-allowed"},
        ):
            with self.subTest(metadata=metadata):
                with self.assertRaises(MemoryBridgeError) as caught:
                    self.store.enqueue(self.enqueue_request("bad-" + str(len(json.dumps(metadata))), metadata=metadata))
                self.assertEqual("memory_bridge_payload_not_portable", caught.exception.code)

    def test_receipt_must_bind_exact_owner_and_payload_and_cursor_is_contiguous(self) -> None:
        first = self.store.enqueue(self.enqueue_request("first"))["outbox"]
        second = self.store.enqueue(self.enqueue_request("second", digest="b" * 64))["outbox"]
        bad = self.acknowledgement(first, "bad")
        bad["receiverReceipt"]["acceptedPayloadDigest"] = "d" * 64
        with self.assertRaises(MemoryBridgeError) as caught:
            self.store.acknowledge(bad)
        self.assertEqual("memory_bridge_receipt_invalid", caught.exception.code)
        second_receipt = self.store.acknowledge(self.acknowledgement(second, "second"))
        self.assertEqual(0, second_receipt["cursor"]["contiguousAcknowledgedSequence"])
        first_receipt = self.store.acknowledge(self.acknowledgement(first, "first"))
        self.assertEqual(2, first_receipt["cursor"]["contiguousAcknowledgedSequence"])
        replayed = self.store.acknowledge(self.acknowledgement(first, "first"))
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual("receiver-intake-only", first_receipt["receipt"]["acknowledgementScope"])
        self.assertFalse(first_receipt["receipt"]["identityResolved"])

    def test_publication_never_becomes_acknowledged_without_exact_receipt(self) -> None:
        outbox = self.store.enqueue(
            self.enqueue_request(
                "publish-one",
                bridge_id="wisdom-to-overwind-publication",
                metadata={"rightsReviewed": True},
            )
        )["outbox"]
        self.assertEqual("pending-receiver-receipt", self.store.projection(outbox["outboxId"])["derivedState"])
        acknowledged = self.store.acknowledge(self.acknowledgement(outbox, "overwind"))
        self.assertTrue(acknowledged["receipt"]["publicationAcknowledged"])
        self.assertEqual("receiver-receipted", self.store.projection(outbox["outboxId"])["derivedState"])

    def test_revocation_is_append_only_and_does_not_invent_remote_retraction(self) -> None:
        outbox = self.store.enqueue(self.enqueue_request("revoked"))["outbox"]
        self.store.acknowledge(self.acknowledgement(outbox, "accepted"))
        request = {
            "schemaVersion": "hapa.memory-bridge-revoke-request.v1",
            "outboxId": outbox["outboxId"],
            "reason": "Operator withdrew the local delivery projection.",
            "authorityRef": {"eventId": "human-decision-1", "eventDigest": "e" * 64},
            "actorId": "human:operator",
        }
        result = self.store.revoke(request)
        self.assertEqual("revoked-local", result["projection"]["derivedState"])
        self.assertFalse(result["revocation"]["remoteRetractionProven"])
        self.assertTrue(self.store.revoke(request)["idempotentReplay"])
        self.assertEqual(1, self.store.cursor(outbox["bridgeId"])["contiguousAcknowledgedSequence"])

    def test_replay_rebuilds_all_cursors_without_external_mutation(self) -> None:
        for index, bridge_id in enumerate(BRIDGE_PROFILES):
            outbox = self.store.enqueue(
                self.enqueue_request(f"bridge-{index}", bridge_id=bridge_id, digest=f"{index + 1:x}" * 64)
            )["outbox"]
            self.store.acknowledge(self.acknowledgement(outbox, str(index)))
        replay = self.store.replay()
        self.assertTrue(replay["ok"])
        self.assertFalse(replay["externalMutationPerformed"])
        self.assertEqual(4, replay["counts"]["memory_bridge_outbox"])
        self.assertTrue(all(item["contiguousAcknowledgedSequence"] == 1 for item in replay["cursors"]))

    def test_replay_rejects_a_resealed_receipt_that_breaks_owner_binding(self) -> None:
        outbox = self.store.enqueue(self.enqueue_request("tamper"))["outbox"]
        receipt = self.store.acknowledge(self.acknowledgement(outbox, "tamper"))["receipt"]
        forged = dict(receipt)
        forged["receiverReceipt"] = dict(forged["receiverReceipt"])
        forged["receiverReceipt"]["receiverNodeId"] = "forged-owner"
        forged.pop("recordDigest")
        digest = hashlib.sha256(
            json.dumps(forged, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        forged["recordDigest"] = digest
        self.db.connection.execute("DROP TRIGGER memory_bridge_receipts_no_update")
        self.db.connection.execute(
            "UPDATE memory_bridge_receipts SET record_json=?,record_digest=? WHERE receipt_id=?",
            (
                json.dumps(forged, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                digest,
                receipt["receiptId"],
            ),
        )
        replay = self.store.replay()
        self.assertFalse(replay["ok"])
        self.assertIn(
            "receiver-receipt-binding-drift",
            {item["reason"] for item in replay["failures"]},
        )

    def test_contract_schemas_are_closed_registered_and_cli_accessible(self) -> None:
        repo = Path(__file__).resolve().parents[1]
        manifest = json.loads((repo / "hapa-node.json").read_text(encoding="utf-8"))
        registrations = {
            "memoryOwnershipMapSchema": "memory-ownership-map.schema.json",
            "memoryBridgeOutboxSchema": "memory-bridge-outbox.schema.json",
            "memoryBridgeReceiptSchema": "memory-bridge-receipt.schema.json",
            "memoryBridgeRevocationSchema": "memory-bridge-revocation.schema.json",
            "memoryBridgeCursorSchema": "memory-bridge-cursor.schema.json",
            "memoryBridgeReplaySchema": "memory-bridge-replay.schema.json",
        }
        for key, name in registrations.items():
            self.assertEqual(f"schemas/{name}", manifest["interfaces"][key])
            schema = json.loads((repo / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"])
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "memory", "bridge-map"])
        self.assertEqual(0, code)
        self.assertEqual("hapa.memory-ownership-map.v1", json.loads(output.getvalue())["schemaVersion"])


if __name__ == "__main__":
    unittest.main()
