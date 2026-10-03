"""Synthetic, local-only outbox verification; no SMTP/Gmail/network sends.

The sole concurrency proof owns two threads (depth one), gives its barrier a
five-second deadline, joins each within five seconds and checks thread return.
HTTP proof reuses the bounded Foundry loopback fixture and its cleanup contract.
"""
import base64
import copy
import io
import json
import sqlite3
import threading
import unittest
from contextlib import redirect_stdout
from http.cookies import SimpleCookie
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story_foundry import FoundryError, command
from hapa_wisdom_studio.story_foundry_epub import export_epub
from hapa_wisdom_studio.kindle_delivery import KindleDelivery, CHUNK_BYTES, get_delivery, post_delivery, sha
from hapa_wisdom_studio.kindle_delivery_cli import main
from hapa_wisdom_studio.server import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
import test_story_foundry as fixture
import test_story_foundry_http as http_fixture


def chapters(suffix=""):
    return [{"id": "ch-1", "type": "chapter", "title": "First", "status": "drafted", "order": 1,
             "content": "A wholly synthetic test story.\n" + "\n".join(sha(str(n).encode()) for n in range(1200)) + suffix},
            {"id": "ch-2", "type": "chapter", "title": "Second", "status": "drafted", "order": 2,
             "content": "The rain stopped. " + suffix, "fields": {"prerequisites": ["ch-1"]}}]


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        fixture.FoundryTests.setUp(self)
        self.addCleanup(lambda: fixture.FoundryTests.tearDown(self))
        self.store.append(self.project, [fixture.package_request(records=chapters())])
        self.delivery = KindleDelivery(self.db)

    def config(self, key="config", addresses=None, auto=True, sender="reader@example.com"):
        current = self.delivery.status(self.project)["settings"]
        return self.delivery.mutate(self.project, "config", {
            "idempotencyKey": key, "expectedSettingsDigest": (current or {}).get("settingsDigest"),
            "recipients": ["Reader_A@kindle.com", "reader_b@kindle.com"] if addresses is None else addresses,
            "senderEmail": sender, "automaticCompletedDrafts": auto})

    def enqueue(self, key="queue"):
        return self.delivery.mutate(self.project, "enqueue", {"idempotencyKey": key})

    def test_snapshot_privacy_per_recipient_dedupe_and_history_preserved(self):
        protected = {name: self.db.all("SELECT * FROM " + name) for name in
                     ["story_foundry_events", "manuscript_versions", "projects", "card_revisions"]}
        self.config()
        first = self.enqueue()
        self.assertEqual(2, first["queuedCount"])
        self.assertEqual(2, self.enqueue("queue-again")["deduplicatedCount"])
        self.assertTrue(self.enqueue()["deduplicated"])
        self.assertEqual(1, len(self.db.all("SELECT * FROM story_delivery_books")))
        self.assertNotIn("base64", json.dumps(self.delivery.status(self.project)))
        self.assertNotIn("A wholly synthetic", json.dumps(self.delivery.events(self.project)))
        self.assertEqual(protected, {name: self.db.all("SELECT * FROM " + name) for name in protected})
        self.assertTrue(self.delivery.replay(self.project)["ok"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("DELETE FROM story_delivery_events")
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute("UPDATE story_delivery_books SET content=x'00'")
        self.db.connection.rollback()

    def test_claim_never_reclaims_and_chunk_payload_is_frozen(self):
        self.config(addresses=["reader@kindle.com"])
        self.enqueue()
        expected = export_epub(self.db, self.project).content
        claim = self.delivery.mutate(self.project, "claim", {"idempotencyKey": "claim"})["claimed"]
        duplicate = self.delivery.mutate(self.project, "claim", {"idempotencyKey": "claim"})
        self.assertTrue(duplicate["claimAlreadyRecorded"])
        self.assertIsNone(duplicate["claimed"])
        self.assertIsNone(self.delivery.mutate(self.project, "claim", {"idempotencyKey": "second-worker"})["claimed"])
        self.store.append(self.project, [fixture.package_request("later", chapters("Later edition."))])
        result, offset, chunks_read = bytearray(), 0, 0
        while offset is not None:
            payload = self.delivery.payload(self.project, claim["deliveryId"], offset)
            result.extend(base64.urlsafe_b64decode(payload["chunk"]["base64Url"]))
            self.assertLessEqual(payload["chunk"]["byteCount"], CHUNK_BYTES)
            offset = payload["chunk"]["nextOffset"]
            chunks_read += 1
        self.assertGreater(chunks_read, 1)
        self.assertEqual(expected, bytes(result))
        self.assertEqual(sha(expected), payload["attachment"]["sha256"])
        with self.assertRaises(FoundryError): self.delivery.payload(self.other, claim["deliveryId"])
        with self.assertRaises(FoundryError): self.delivery.payload(self.project, claim["deliveryId"], 1)
        self.delivery.mutate(self.project, "result", {"idempotencyKey": "unknown", "deliveryId": claim["deliveryId"],
                             "attemptId": claim["attemptId"], "status": "unknown", "error": "Connector timed out after submission"})
        self.assertIsNone(self.delivery.mutate(self.project, "claim", {"idempotencyKey": "do-not-retry"})["claimed"])
        with self.assertRaises(FoundryError): self.delivery.payload(self.project, claim["deliveryId"])
        self.assertTrue(self.delivery.replay(self.project)["ok"])

    def test_config_conflicts_cancel_pending_and_recheck_claimed(self):
        first = self.config()
        before = len(self.delivery.events(self.project))
        with self.assertRaises(FoundryError):
            self.delivery.mutate(self.project, "config", {"idempotencyKey": "stale", "expectedSettingsDigest": None,
                "recipients": ["reader@kindle.com"], "senderEmail": "reader@example.com", "automaticCompletedDrafts": True})
        self.assertEqual(before, len(self.delivery.events(self.project)))
        self.enqueue()
        self.config("remove-one", addresses=["Reader_A@kindle.com"])
        status = self.delivery.status(self.project)
        self.assertEqual(1, status["counts"]["cancelled"])
        claim = self.delivery.mutate(self.project, "claim", {"idempotencyKey": "claim"})["claimed"]
        self.config("remove-all", addresses=[], auto=False)
        with self.assertRaises(FoundryError): self.delivery.payload(self.project, claim["deliveryId"])
        self.assertIsNone(self.delivery.mutate(self.project, "claim", {"idempotencyKey": "none"})["claimed"])

    def test_automatic_only_explicit_completion_not_package_or_discovery(self):
        self.config()
        before = self.delivery.events(self.project)
        with self.assertRaises(FoundryError) as rejected:
            self.delivery.mutate(self.project, "discover", {"idempotencyKey": "initial"})
        self.assertEqual("delivery_discovery_retired", rejected.exception.code)
        self.assertEqual(before, self.delivery.events(self.project))
        self.store.append(self.project, [fixture.package_request("only-last", [chapters("partial")[1]])])
        self.store.append(self.project, [fixture.package_request("whole", chapters("new"))])
        self.assertEqual(0, self.delivery.status(self.project)["counts"]["queued"])
        request = {"idempotencyKey": "finished", "data": self.store.completion_template(self.project)["data"]}
        self.assertEqual(2, self.store.complete(self.project, request)["delivery"]["queuedCount"])
        self.assertEqual(0, self.store.complete(self.project, request)["delivery"]["queuedCount"])
        self.assertEqual(2, self.enqueue("manual-same")["deduplicatedCount"])
        self.config("disable", auto=False)
        self.assertEqual(2, self.delivery.status(self.project)["counts"]["cancelled"])

    def test_current_edit_after_full_package_does_not_auto_send(self):
        self.config()
        self.store.append(self.project, [fixture.package_request("whole", chapters("new"))])
        current = self.store.detail(self.project, "ch-2")["record"]
        changed = chapters("individual revision")[1]
        self.store.append(self.project, [command("record-revised", "individual", {
            "record": changed, "expectedRecordDigest": current["recordDigest"], "reason": "An unfinished editing session"})])
        self.assertEqual(0, self.delivery.status(self.project)["counts"]["queued"])

    def test_imported_send_truth_and_no_resending(self):
        self.config()
        book = export_epub(self.db, self.project)
        request = {"idempotencyKey": "import", "snapshotDigest": book.snapshot_digest,
                   "recipients": ["reader_a@kindle.com", "reader_b@kindle.com"], "senderEmail": "reader@example.com",
                   "messageId": "synthetic-message-id", "sentAt": "2026-01-01T00:00:00Z", "attachmentDigest": sha(book.content)}
        result = self.delivery.mutate(self.project, "import-sent", request)
        self.assertEqual(2, result["importedCount"])
        self.assertTrue(all(item["receiptBinding"] == "snapshot-and-attachment" for item in result["deliveries"]))
        self.assertFalse(any("attemptId" in item for item in result["deliveries"]))
        self.assertEqual(2, self.enqueue()["deduplicatedCount"])
        self.assertIsNone(self.delivery.mutate(self.project, "claim", {"idempotencyKey": "claim"})["claimed"])
        bad = {**request, "idempotencyKey": "bad", "snapshotDigest": "0" * 64}
        before = self.delivery.events(self.project)
        with self.assertRaises(FoundryError): self.delivery.mutate(self.project, "import-sent", bad)
        self.assertEqual(before, self.delivery.events(self.project))

    def test_closed_commands_no_header_injection_and_cli_dry_run(self):
        for address in ["someone@example.com", "reader@kindle.com\r\nBcc:bad@example.com", "Name <reader@kindle.com>"]:
            with self.assertRaises(FoundryError): self.config(addresses=[address])
        self.assertEqual([], self.delivery.events(self.project))
        self.config()
        before = self.delivery.events(self.project)
        path = Path(self.temp.name) / "command.json"
        path.write_text(json.dumps({"idempotencyKey": "dry-queue"}))
        output = io.StringIO()
        with redirect_stdout(output):
            status = main(["--db", str(self.db_path), "--dry-run", "enqueue", "--project", self.project, "--file", str(path)])
        self.assertEqual(0, status, output.getvalue())
        self.assertEqual(2, json.loads(output.getvalue())["queuedCount"])
        self.assertEqual(before, self.delivery.events(self.project))
        self.assertEqual([], self.db.all("SELECT * FROM story_delivery_books"))
        with self.assertRaises(FoundryError):
            post_delivery(self.db, ["v1", "projects", self.project, "story-delivery", "enqueue"], "",
                          {"idempotencyKey": "forged", "actor": "human"}, False)

    def test_explicit_recovery_only_for_definite_failure_or_unsent_cancellation(self):
        self.config(addresses=["reader@kindle.com"])
        item = self.enqueue()["deliveries"][0]
        self.config("disable", addresses=[], auto=False)
        self.config("restore", addresses=["reader@kindle.com"], auto=False)
        request = {"idempotencyKey": "explicit-requeue", "deliveryId": item["deliveryId"], "reason": "Restore a cancelled unsent request"}
        self.delivery.mutate(self.project, "requeue", request)
        claim = self.delivery.mutate(self.project, "claim", {"idempotencyKey": "claim"})["claimed"]
        with self.assertRaises(FoundryError): self.delivery.mutate(self.project, "requeue", {**request, "idempotencyKey": "cannot-requeue-sending"})
        self.delivery.mutate(self.project, "result", {"idempotencyKey": "failed", "deliveryId": claim["deliveryId"],
            "attemptId": claim["attemptId"], "status": "failed", "error": "Sender profile check failed before invoking Gmail"})
        self.delivery.mutate(self.project, "requeue", {**request, "idempotencyKey": "explicit-failure-recovery"})
        old_retry = self.delivery.mutate(self.project, "claim", {"idempotencyKey": "claim"})
        self.assertIsNone(old_retry["claimed"])
        next_claim = self.delivery.mutate(self.project, "claim", {"idempotencyKey": "next-claim"})["claimed"]
        self.assertNotEqual(claim["attemptId"], next_claim["attemptId"])
        self.delivery.mutate(self.project, "result", {"idempotencyKey": "unknown", "deliveryId": next_claim["deliveryId"],
            "attemptId": next_claim["attemptId"], "status": "unknown", "error": "No transport response"})
        with self.assertRaises(FoundryError): self.delivery.mutate(self.project, "requeue", {**request, "idempotencyKey": "cannot-requeue-unknown"})
        reconciliation = {"idempotencyKey": "reconciled", "deliveryId": next_claim["deliveryId"], "attemptId": next_claim["attemptId"],
                          "messageId": "confirmed-synthetic-id", "reason": "Operator matched the exact recipient and attachment in Gmail Sent"}
        with self.assertRaises(FoundryError):
            self.delivery.mutate(self.project, "reconcile", {**reconciliation, "attemptId": claim["attemptId"]})
        result = self.delivery.mutate(self.project, "reconcile", reconciliation)
        self.assertEqual("sent", result["delivery"]["status"])
        self.assertIsNone(self.delivery.mutate(self.project, "claim", {"idempotencyKey": "after-reconcile"})["claimed"])
        self.assertTrue(self.delivery.replay(self.project)["ok"])

    def test_concurrent_claims_one_owner_and_return_to_thread_baseline(self):
        self.config(addresses=["reader@kindle.com"])
        self.enqueue()
        baseline = {t.ident for t in threading.enumerate()}
        barrier, results, errors = threading.Barrier(3, timeout=5), [], []
        def run(number):
            try:
                with Database(self.db_path) as db:
                    store = KindleDelivery(db)
                    barrier.wait()
                    results.append(store.mutate(self.project, "claim", {"idempotencyKey": "parallel-" + str(number)})["claimed"])
            except Exception as error:
                errors.append(str(error))
        threads = [threading.Thread(target=run, args=(n,), name="delivery-claim-test-" + str(n)) for n in range(2)]
        try:
            for thread in threads: thread.start()
            barrier.wait()
        finally:
            for thread in threads: thread.join(5)
        self.assertEqual([], errors)
        self.assertEqual(1, sum(result is not None for result in results))
        self.assertFalse([t for t in threading.enumerate() if t.ident not in baseline and t.is_alive()])


class DeliveryHttpTests(unittest.TestCase):
    setUp = http_fixture.FoundryHttpTests.setUp
    stop_server = http_fixture.FoundryHttpTests.stop_server
    request = http_fixture.FoundryHttpTests.request

    def test_authenticated_closed_routes_and_payload_scope(self):
        root = f"/v1/projects/{self.project}/story-delivery"
        self.assertEqual(401, self.request(root, headers={})[0])
        status, body, _ = self.request(root)
        self.assertEqual(200, status, body)
        self.assertIsNone(body["settings"])
        self.assertEqual(400, self.request(root + "?unknown=")[0])
        body = {"idempotencyKey": "config", "expectedSettingsDigest": None,
                "recipients": ["reader@kindle.com"], "senderEmail": "reader@example.com", "automaticCompletedDrafts": True}
        status, result, _ = self.request(root + "/config", "POST", body)
        self.assertEqual(200, status, result)
        self.assertEqual("requester:authenticated-api", KindleDelivery(self.db).events(self.project)[0]["actorId"])
        self.assertEqual(409, self.request(root + "/enqueue", "POST", {"idempotencyKey": "unfinished"})[0])
        self.store.append(self.project, [fixture.package_request("whole", chapters())])
        status, result, _ = self.request(root + "/enqueue", "POST", {"idempotencyKey": "queue"})
        self.assertEqual(200, status, result)
        delivery_id = result["deliveries"][0]["deliveryId"]
        payload_url = root + "/deliveries/" + delivery_id + "/payload"
        self.assertEqual(409, self.request(payload_url)[0])
        self.assertEqual(200, self.request(root + "/claim", "POST", {"idempotencyKey": "claim"})[0])
        status, payload, headers = self.request(payload_url + "?offset=0")
        self.assertEqual(200, status, payload)
        self.assertIn("base64Url", payload["chunk"])
        self.assertIn("no-store", headers["Cache-Control"])
        self.assertEqual(400, self.request(payload_url + "?offset=1")[0])
        self.assertEqual(404, self.request(f"/v1/projects/{self.other}/story-delivery/deliveries/{delivery_id}/payload")[0])
        first_party = {"Origin": self.base, "Sec-Fetch-Site": "same-origin", "X-Hapa-Intent": "first-party-session"}
        status, _, headers = self.request("/session/first-party", "POST", headers=first_party)
        self.assertEqual(200, status)
        cookies = SimpleCookie()
        for value in headers.get_all("Set-Cookie"): cookies.load(value)
        browser = {**first_party, "Cookie": "; ".join(f"{k}={v.value}" for k, v in cookies.items()),
                   "Content-Type": "application/json"}
        current = KindleDelivery(self.db).status(self.project)["settings"]
        changed = {**body, "idempotencyKey": "human-config", "expectedSettingsDigest": current["settingsDigest"]}
        self.assertEqual(403, self.request(root + "/config", "POST", changed, browser)[0])
        status, result, _ = self.request(root + "/config", "POST", changed,
                                         {**browser, CSRF_HEADER_NAME: cookies[CSRF_COOKIE_NAME].value})
        self.assertEqual(200, status, result)
        self.assertEqual("human:authenticated-operator", KindleDelivery(self.db).events(self.project)[-1]["actorId"])


if __name__ == "__main__": unittest.main()
