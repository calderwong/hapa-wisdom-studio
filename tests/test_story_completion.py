"""Explicit manuscript completion, atomic delivery hook, and closed surfaces.

No transport is invoked. Core fixtures have no processes or threads. The HTTP
fixture owns the existing bounded loopback server and verifies full cleanup.
"""
import copy
import io
import json
import unittest
from contextlib import redirect_stdout
from http.cookies import SimpleCookie
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story_foundry import FoundryError, command
from hapa_wisdom_studio.story_foundry_cli import main
from hapa_wisdom_studio.kindle_delivery import KindleDelivery, sha
from hapa_wisdom_studio.story_foundry_epub import export_epub
from hapa_wisdom_studio.server import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
import test_kindle_delivery as delivery_fixture
import test_story_foundry as fixture
import test_story_foundry_http as http_fixture


class CompletionTests(unittest.TestCase):
    setUp = delivery_fixture.DeliveryTests.setUp
    config = delivery_fixture.DeliveryTests.config

    def request(self, key="complete"):
        return {"idempotencyKey": key, "data": self.store.completion_template(self.project)["data"]}

    def test_exact_completion_is_atomic_durable_and_prose_preserving(self):
        self.config()
        original = self.store.projection(self.project, full=True)
        protected = {name: self.db.all("SELECT * FROM " + name) for name in ["projects", "manuscript_versions", "card_revisions"]}
        template = self.store.completion_template(self.project)
        self.assertEqual(2, template["chapterCount"])
        self.assertEqual(original["tail"], self.store.projection(self.project)["tail"])
        result = self.store.complete(self.project, {"idempotencyKey": "done", "data": template["data"]})
        self.assertTrue(result["completion"]["current"])
        self.assertEqual(2, result["delivery"]["queuedCount"])
        self.assertFalse(result["delivery"]["transportDispatched"])
        after = self.store.projection(self.project, full=True)
        self.assertEqual(original["records"], after["records"])
        self.assertEqual(protected, {name: self.db.all("SELECT * FROM " + name) for name in protected})
        self.assertTrue(self.store.replay(self.project)["ok"])
        self.assertTrue(self.delivery.replay(self.project)["ok"])
        self.store.append(self.project, [command("note-added", "note", {"recordId": None, "body": "An editorial note.", "supersedesEventId": None})])
        self.assertTrue(self.store.projection(self.project)["completion"]["current"])
        with Database(self.db_path) as restarted:
            status = KindleDelivery(restarted).status(self.project)
            self.assertEqual(2, status["counts"]["queued"])
            self.assertEqual("none", status["transport"]["schedulerStatus"])

    def test_stale_tail_wrong_snapshot_missing_chapter_and_incomplete_fail_closed(self):
        self.config()
        request = self.request()
        for change in [{"snapshotDigest": "0" * 64}, {"chapterDigests": {}}, {"expectedTailDigest": "0" * 64}]:
            with self.subTest(change=change), self.assertRaises(FoundryError):
                self.store.complete(self.project, {**request, "data": {**request["data"], **change}})
        self.assertEqual([], self.store.projection(self.project)["completions"])
        self.store.append(self.project, [command("note-added", "note", {"recordId": None, "body": "Changed context.", "supersedesEventId": None})])
        with self.assertRaises(FoundryError) as stale: self.store.complete(self.project, request)
        self.assertEqual("foundry_stale_revision", stale.exception.code)
        current = self.store.detail(self.project, "ch-1")["record"]
        record = {key: current[key] for key in ["id", "type", "title", "content", "status", "order", "fields", "links"]}
        record["content"] = "A changed beginning; the later chapter needs review."
        self.store.append(self.project, [command("record-revised", "edit", {"record": record, "expectedRecordDigest": current["recordDigest"], "reason": "Rewrite in progress"})])
        with self.assertRaises(FoundryError) as incomplete: self.store.completion_template(self.project)
        self.assertEqual("foundry_completion_incomplete", incomplete.exception.code)
        self.assertEqual(0, self.delivery.status(self.project)["counts"]["queued"])

    def test_completion_and_blob_roll_back_when_delivery_hook_fails(self):
        self.config()
        request = self.request()
        tables = ["story_foundry_events", "story_delivery_events", "story_delivery_books", "events"]
        before = {table: self.db.all("SELECT * FROM " + table) for table in tables}
        freeze = KindleDelivery._freeze
        def fail_after_freeze(store, book):
            freeze(store, book)
            raise FoundryError("Synthetic storage boundary failure")
        with patch.object(KindleDelivery, "_freeze", fail_after_freeze), self.assertRaises(FoundryError):
            self.store.complete(self.project, request)
        self.assertEqual(before, {table: self.db.all("SELECT * FROM " + table) for table in tables})
        self.assertEqual(2, self.store.complete(self.project, request)["delivery"]["queuedCount"])

    def test_retry_does_not_retroactively_queue_when_auto_is_later_enabled(self):
        self.config(auto=False)
        request = self.request()
        saved = self.store.complete(self.project, request)
        self.assertEqual(0, saved["delivery"]["queuedCount"])
        self.config("enable", auto=True)
        retried = self.store.complete(self.project, request)
        self.assertEqual(0, retried["delivery"]["queuedCount"])
        self.assertTrue(retried["delivery"]["deduplicated"])
        self.assertEqual(0, self.delivery.status(self.project)["counts"]["queued"])
        self.store.append(self.project, [fixture.package_request("new", delivery_fixture.chapters("new edition"))])
        self.assertFalse(self.store.projection(self.project)["completion"]["current"])
        latest = self.store.complete(self.project, self.request("new-complete"))
        old_retry = self.store.complete(self.project, request)
        self.assertFalse(old_retry["completion"]["current"])
        self.assertEqual(saved["completion"]["eventId"], old_retry["completion"]["eventId"])
        self.assertTrue(latest["completion"]["current"])
        self.assertEqual(2, self.delivery.status(self.project)["counts"]["queued"])

    def test_imported_gmail_receipts_dedupe_explicit_completion(self):
        self.config()
        book = export_epub(self.db, self.project)
        receipt = {"idempotencyKey": "past-send", "snapshotDigest": book.snapshot_digest, "attachmentDigest": sha(book.content),
                   "senderEmail": "reader@example.com", "recipients": ["Reader_A@kindle.com", "reader_b@kindle.com"],
                   "messageId": "synthetic-historical-id", "sentAt": "2026-01-01T00:00:00Z"}
        self.delivery.mutate(self.project, "import-sent", receipt)
        before = copy.deepcopy(self.delivery.status(self.project)["deliveries"])
        result = self.store.complete(self.project, self.request())
        self.assertEqual(0, result["delivery"]["queuedCount"])
        self.assertEqual(2, result["delivery"]["deduplicatedCount"])
        self.assertEqual(before, self.delivery.status(self.project)["deliveries"])

    def test_cli_dry_run_and_final_batch_position(self):
        self.config()
        request = self.request()
        path = Path(self.temp.name) / "completion.json"
        path.write_text(json.dumps(request))
        before = self.store.events(self.project)
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--db", str(self.db_path), "--dry-run", "complete", "--project", self.project, "--file", str(path)])
        self.assertEqual(0, code, output.getvalue())
        self.assertEqual(2, json.loads(output.getvalue())["delivery"]["queuedCount"])
        self.assertEqual(before, self.store.events(self.project))
        completion = command("draft-completed", request["idempotencyKey"], request["data"])
        with self.assertRaises(FoundryError): self.store.append(self.project, [completion, completion])
        with self.assertRaises(FoundryError):
            self.delivery.mutate(self.project, "completion-trigger", {"idempotencyKey": "bypass", "completionEventId": "missing"})


class CompletionHttpTests(unittest.TestCase):
    setUp = http_fixture.FoundryHttpTests.setUp
    stop_server = http_fixture.FoundryHttpTests.stop_server
    request = http_fixture.FoundryHttpTests.request

    def test_completion_template_read_and_authenticated_csrf_write(self):
        self.assertEqual(401, self.request(self.root + "/completion-template", headers={})[0])
        self.assertEqual(409, self.request(self.root + "/completion-template")[0])
        self.store.append(self.project, [fixture.package_request("whole", delivery_fixture.chapters())])
        before = self.store.events(self.project)
        status, template, _ = self.request(self.root + "/completion-template")
        self.assertEqual(200, status, template)
        self.assertEqual(before, self.store.events(self.project))
        first_party = {"Origin": self.base, "Sec-Fetch-Site": "same-origin", "X-Hapa-Intent": "first-party-session"}
        status, _, headers = self.request("/session/first-party", "POST", headers=first_party)
        cookies = SimpleCookie()
        for value in headers.get_all("Set-Cookie"): cookies.load(value)
        browser = {**first_party, "Cookie": "; ".join(f"{k}={v.value}" for k, v in cookies.items()), "Content-Type": "application/json"}
        body = {"idempotencyKey": "human-complete", "data": template["data"]}
        self.assertEqual(403, self.request(self.root + "/complete", "POST", body, browser)[0])
        status, result, _ = self.request(self.root + "/complete", "POST", body, {**browser, CSRF_HEADER_NAME: cookies[CSRF_COOKIE_NAME].value})
        self.assertEqual(200, status, result)
        self.assertEqual("human:authenticated-operator", result["completion"]["actorId"])
        self.assertEqual(0, result["delivery"]["queuedCount"])
        self.assertEqual(400, self.request(self.root + "/completion-template?unexpected=")[0])
        delivery_root = f"/v1/projects/{self.project}/story-delivery"
        self.assertEqual(410, self.request(delivery_root + "/discover", "POST", {"idempotencyKey": "retired"})[0])


if __name__ == "__main__": unittest.main()
