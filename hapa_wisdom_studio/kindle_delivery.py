"""Project-scoped Kindle preferences and a durable, connector-drained outbox.

This module never sends mail, launches a worker or performs network I/O. An
active writing workflow claims one delivery before contacting its transport.
An interrupted claim is never automatically reclaimed or retried.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import re
from datetime import datetime, timezone

from .db import json_dump, json_load, utc_now
from .story_foundry import FoundryError, StoryFoundry, digest, fields, identifier, text
from .story_foundry_epub import build_epub

SCHEMA = "hapa.story-delivery.v1"
CHUNK_BYTES = 16 * 1024
MAX_BOOK_BYTES = 16 * 1024 * 1024
STATES = ("queued", "sending", "sent", "failed", "unknown", "cancelled")


def require(condition, message, code="delivery_contract_invalid", status=400):
    if not condition:
        raise FoundryError(message, code, status)


def email(value, kindle=False):
    text(value, "email address", 254)
    require(bool(re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?\.[A-Za-z]{2,63}", value)),
            "Enter an ordinary email address without spaces or a display name")
    require(not kindle or value.lower().endswith("@kindle.com"), "Kindle recipients must end in @kindle.com")
    return value


def recipients(values, allow_empty=False):
    require(isinstance(values, list) and (allow_empty or bool(values)) and len(values) <= 10,
            "Provide up to ten Kindle addresses")
    result = [email(value, True) for value in values]
    require(len({value.casefold() for value in result}) == len(result), "Do not repeat a Kindle address")
    return result


def sha(value):
    return hashlib.sha256(value).hexdigest()


class KindleDelivery:
    def __init__(self, db):
        self.db = db
        # Initialize before transactions: SQLite executescript commits a pending
        # transaction. No store constructor is called inside the write boundary.
        self.foundry = StoryFoundry(db)
        db.connection.executescript("""
        CREATE TABLE IF NOT EXISTS story_delivery_events (
          id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
          sequence INTEGER NOT NULL, idempotency_key TEXT NOT NULL,
          request_digest TEXT NOT NULL, previous_digest TEXT, event_digest TEXT NOT NULL,
          payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
          UNIQUE(project_id,sequence), UNIQUE(project_id,idempotency_key));
        CREATE TABLE IF NOT EXISTS story_delivery_books (
          attachment_digest TEXT PRIMARY KEY, content BLOB NOT NULL,
          byte_count INTEGER NOT NULL, created_at TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS story_delivery_events_no_update BEFORE UPDATE ON story_delivery_events
          BEGIN SELECT RAISE(ABORT, 'Story delivery history is append-only'); END;
        CREATE TRIGGER IF NOT EXISTS story_delivery_events_no_delete BEFORE DELETE ON story_delivery_events
          BEGIN SELECT RAISE(ABORT, 'Story delivery history is append-only'); END;
        CREATE TRIGGER IF NOT EXISTS story_delivery_books_no_update BEFORE UPDATE ON story_delivery_books
          BEGIN SELECT RAISE(ABORT, 'Story delivery attachments are immutable'); END;
        CREATE TRIGGER IF NOT EXISTS story_delivery_books_no_delete BEFORE DELETE ON story_delivery_books
          BEGIN SELECT RAISE(ABORT, 'Story delivery attachments are immutable'); END;
        """)

    def events(self, project):
        self.foundry._project(project)
        return [json_load(row["payload_json"], {}) for row in self.db.all(
            "SELECT payload_json FROM story_delivery_events WHERE project_id=? ORDER BY sequence", (project,))]

    @staticmethod
    def fold(events):
        settings, deliveries, cursor = None, {}, 0
        for event in events:
            data = event["data"]
            if "settings" in data:
                settings = copy.deepcopy(data["settings"])
            if "afterFoundrySequence" in data:
                cursor = data["afterFoundrySequence"]
            for delivery in data.get("deliveries", []):
                deliveries[delivery["deliveryId"]] = copy.deepcopy(delivery)
        return settings, deliveries, cursor

    def status(self, project):
        events = self.events(project)
        settings, deliveries, cursor = self.fold(events)
        values = sorted(deliveries.values(), key=lambda value: (value["queuedAt"], value["deliveryId"]), reverse=True)
        return {"schemaVersion": SCHEMA, "projectId": project, "settings": settings,
                "deliveries": values, "counts": {state: sum(d["status"] == state for d in values) for state in STATES},
                "transport": {"kind": "codex-gmail", "nativeSender": False,
                              "dispatchMode": "active-workflow", "schedulerStatus": "none",
                              "polling": False, "trigger": "explicit-draft-completion",
                              "deliveryToDeviceVerified": False},
                "discovery": {"afterFoundrySequence": cursor},
                "tail": {"sequence": len(events), "digest": events[-1]["eventDigest"]} if events else None}

    def _book(self, project):
        require(self.foundry.replay(project)["ok"], "Foundry history failed verification", "foundry_integrity_failed", 409)
        projection = self.foundry.projection(project, full=True)
        book = build_epub(projection)
        require(len(book.content) <= MAX_BOOK_BYTES, "This EPUB exceeds the mailer's 16 MiB attachment limit", "delivery_book_too_large", 409)
        return book, projection

    def _freeze(self, book):
        attachment = sha(book.content)
        old = self.db.one("SELECT byte_count,content FROM story_delivery_books WHERE attachment_digest=?", (attachment,))
        if old:
            require(old["byte_count"] == len(book.content) and old["content"] == book.content,
                    "Frozen attachment failed verification", "delivery_integrity_failed", 409)
        else:
            self.db.connection.execute("INSERT INTO story_delivery_books VALUES (?,?,?,?)",
                                       (attachment, book.content, len(book.content), utc_now()))
        return attachment

    def _queue(self, project, settings, existing, book, trigger, package_id=None):
        require(settings and settings["recipients"], "Save Kindle destinations before queuing a book", "delivery_not_configured", 409)
        attachment = None
        queued, deduplicated = [], 0
        for address in settings["recipients"]:
            delivery_id = "delivery-" + digest({"project": project, "snapshot": book.snapshot_digest, "recipient": address.casefold()})[:32]
            if delivery_id in existing:
                deduplicated += 1
                continue
            if attachment is None:
                attachment = self._freeze(book)
            queued.append({"deliveryId": delivery_id, "recipient": address, "senderEmail": settings["senderEmail"],
                           "settingsDigest": settings["settingsDigest"], "snapshotDigest": book.snapshot_digest,
                           "attachmentDigest": attachment, "filename": book.filename, "byteCount": len(book.content),
                           "chapterCount": book.chapter_count, "status": "queued", "trigger": trigger,
                           "packageEventId": package_id, "queuedAt": utc_now()})
        return {"deliveries": queued, "queuedCount": len(queued), "deduplicatedCount": deduplicated}

    def mutate(self, project, operation, request, actor="requester:local-cli"):
        require(operation != "completion-trigger", "Completion delivery is owned by the explicit Foundry completion command", "delivery_completion_required", 409)
        if operation == "discover":
            raise FoundryError("Package scanning is retired. Mark the exact draft complete through Story Foundry; no polling or chat wakeup is used.",
                               "delivery_discovery_retired", 410)
        with self.db.transaction():
            result = self._append_in_transaction(project, operation, request, actor)
        result["projection"] = self.status(project)
        return result

    def _append_in_transaction(self, project, operation, request, actor):
        require(self.db.connection.in_transaction, "Delivery append requires its owner's active transaction")
        require(isinstance(request, dict), "A delivery command must be a JSON object")
        identifier(request.get("idempotencyKey"), "idempotencyKey")
        text(actor, "authenticated actor", 300)
        require(len(json_dump(request)) <= 32000, "Delivery command is too large")
        request_hash = digest({"operation": operation, "request": request, "actorId": actor})
        require(self.replay(project)["ok"], "Delivery history failed verification", "delivery_integrity_failed", 409)
        events = self.events(project)
        prior = next((e for e in events if e["idempotencyKey"] == request["idempotencyKey"]), None)
        if prior:
            require(prior["requestDigest"] == request_hash, "Idempotency key belongs to a different delivery command", "delivery_conflict", 409)
            result = {"ok": True, "deduplicated": True, **copy.deepcopy(prior["data"]), "eventId": prior["eventId"]}
            if operation == "claim":
                result["claimed"] = None
                result["claimAlreadyRecorded"] = True
        else:
            settings, deliveries, cursor = self.fold(events)
            data = self._apply(project, operation, request, settings, deliveries, cursor)
            event_id = "delivery-event-" + digest({"project": project, "key": request["idempotencyKey"]})[:32]
            event = {"schemaVersion": SCHEMA, "eventId": event_id, "projectId": project,
                     "sequence": len(events) + 1, "previousDigest": events[-1]["eventDigest"] if events else None,
                     "idempotencyKey": request["idempotencyKey"], "requestDigest": request_hash,
                     "operation": operation, "request": copy.deepcopy(request), "data": data,
                     "actorId": actor, "recordedAt": utc_now()}
            event["eventDigest"] = digest(event)
            self.db.connection.execute("INSERT INTO story_delivery_events VALUES (?,?,?,?,?,?,?,?,?)",
                                       (event_id, project, event["sequence"], request["idempotencyKey"], request_hash,
                                        event["previousDigest"], event["eventDigest"], json_dump(event), event["recordedAt"]))
            self.db.append_event("story-delivery." + operation, "story-delivery", project,
                                 {"eventId": event_id, "eventDigest": event["eventDigest"], "sequence": event["sequence"]},
                                 actor_id=actor, connection=self.db.connection)
            result = {"ok": True, "deduplicated": False, **copy.deepcopy(data), "eventId": event_id}
        return result

    def queue_completion(self, project, completion_id, actor):
        result = self._append_in_transaction(project, "completion-trigger", {
            "idempotencyKey": "completion-" + completion_id, "completionEventId": completion_id}, actor)
        return {"queuedCount": 0 if result["deduplicated"] else result["queuedCount"],
                "deduplicatedCount": result["deduplicatedCount"] + (result["queuedCount"] if result["deduplicated"] else 0),
                "deliveryIds": [item["deliveryId"] for item in result["deliveries"]],
                "eventId": result["eventId"], "trigger": "explicit-draft-completion", "transportDispatched": False,
                "reason": "completion-already-recorded" if result["deduplicated"] else result.get("reason", "queued-for-active-workflow"),
                "deduplicated": result["deduplicated"]}

    def _apply(self, project, operation, request, settings, deliveries, cursor):
        if operation == "config":
            fields(request, {"idempotencyKey", "expectedSettingsDigest", "recipients", "senderEmail", "automaticCompletedDrafts"})
            require(request["expectedSettingsDigest"] == (settings or {}).get("settingsDigest"),
                    "Delivery settings changed; reload before saving", "delivery_stale_settings", 409)
            require(type(request["automaticCompletedDrafts"]) is bool, "Automatic delivery must be true or false")
            config = {"recipients": recipients(request["recipients"], True), "senderEmail": email(request["senderEmail"]),
                      "automaticCompletedDrafts": request["automaticCompletedDrafts"], "recordedAt": utc_now()}
            require(not config["automaticCompletedDrafts"] or bool(config["recipients"]), "Automatic delivery requires at least one Kindle destination")
            config["settingsDigest"] = digest(config)
            config["authorization"] = "project-kindle-delivery-only"
            cancelled = []
            for item in deliveries.values():
                if item["status"] == "queued" and (item["recipient"].casefold() not in {r.casefold() for r in config["recipients"]}
                   or item["senderEmail"].casefold() != config["senderEmail"].casefold()
                   or (item["trigger"] == "completed-draft" and not config["automaticCompletedDrafts"])):
                    cancelled.append({**item, "status": "cancelled", "completedAt": utc_now(), "error": "Delivery settings changed before sending"})
            # Keep old cursor receipts replayable. New queues are driven only
            # by explicit completion, never scanning this historical cursor.
            after = (self.foundry.projection(project)["tail"] or {}).get("sequence", 0) if not settings or not settings["automaticCompletedDrafts"] else cursor
            return {"settings": config, "deliveries": cancelled, "afterFoundrySequence": after}
        if operation == "enqueue":
            fields(request, {"idempotencyKey"})
            book, _ = self._book(project)
            return self._queue(project, settings, deliveries, book, "manual")
        if operation == "completion-trigger":
            fields(request, {"idempotencyKey", "completionEventId"})
            source_events = self.foundry.events(project)
            require(source_events and source_events[-1]["eventId"] == request["completionEventId"]
                    and source_events[-1]["kind"] == "draft-completed",
                    "Delivery must bind the just-recorded explicit completion", "delivery_completion_required", 409)
            data = {"deliveries": [], "queuedCount": 0, "deduplicatedCount": 0,
                    "completionEventId": request["completionEventId"], "reason": "automatic-delivery-disabled"}
            if not settings or not settings["automaticCompletedDrafts"]:
                return data
            book, projection = self._book(project)
            require(projection["completion"]["current"] and book.snapshot_digest == source_events[-1]["data"]["snapshotDigest"],
                    "Completion no longer matches the current book", "delivery_snapshot_conflict", 409)
            data.update(self._queue(project, settings, deliveries, book, "completed-draft"))
            for item in data["deliveries"]:
                item["completionEventId"] = request["completionEventId"]
            data["reason"] = "queued-for-active-workflow" if data["queuedCount"] else "snapshot-already-recorded"
            return data
        if operation == "claim":
            fields(request, {"idempotencyKey"}, {"deliveryId"})
            if "deliveryId" in request:
                identifier(request["deliveryId"], "deliveryId")
                require(request["deliveryId"] in deliveries, "Unknown delivery in this project", "delivery_scope_unknown", 404)
            candidates = sorted((d for d in deliveries.values() if d["status"] == "queued"
                                 and ("deliveryId" not in request or d["deliveryId"] == request["deliveryId"])),
                                key=lambda d: (d["queuedAt"], d["deliveryId"]))
            if not candidates:
                return {"deliveries": [], "claimed": None}
            delivery = candidates[0]
            require(settings and delivery["recipient"].casefold() in {r.casefold() for r in settings["recipients"]}
                    and delivery["senderEmail"].casefold() == settings["senderEmail"].casefold()
                    and (delivery["trigger"] != "completed-draft" or settings["automaticCompletedDrafts"]),
                    "This delivery is no longer authorized by current settings", "delivery_settings_changed", 409)
            self._attachment(delivery)
            claimed = {**delivery, "status": "sending", "attemptId": "attempt-" + digest({"project": project, "key": request["idempotencyKey"]})[:32],
                       "startedAt": utc_now()}
            return {"deliveries": [claimed], "claimed": claimed}
        if operation == "requeue":
            fields(request, {"idempotencyKey", "deliveryId", "reason"})
            identifier(request["deliveryId"], "deliveryId")
            text(request["reason"], "explicit recovery reason", 2000)
            delivery = deliveries.get(request["deliveryId"])
            require(delivery is not None, "Unknown delivery in this project", "delivery_scope_unknown", 404)
            require(delivery["status"] in {"failed", "cancelled"},
                    "Only a definite failure or an unsent cancellation may be explicitly requeued; reconcile unknown attempts instead",
                    "delivery_requeue_forbidden", 409)
            require(settings and delivery["recipient"].casefold() in {r.casefold() for r in settings["recipients"]},
                    "Restore this Kindle destination in settings before requeuing", "delivery_settings_changed", 409)
            self._attachment(delivery)
            item = {key: value for key, value in delivery.items() if key not in
                    {"attemptId", "startedAt", "completedAt", "error", "messageId"}}
            item.update(status="queued", trigger="manual", senderEmail=settings["senderEmail"],
                        settingsDigest=settings["settingsDigest"], queuedAt=utc_now(), recoveryReason=request["reason"],
                        previousAttemptId=delivery.get("attemptId"))
            return {"deliveries": [item], "queuedCount": 1, "deduplicatedCount": 0}
        if operation == "result":
            fields(request, {"idempotencyKey", "deliveryId", "attemptId", "status"}, {"messageId", "error"})
            identifier(request["deliveryId"], "deliveryId")
            identifier(request["attemptId"], "attemptId")
            delivery = deliveries.get(request["deliveryId"])
            require(delivery is not None, "Unknown delivery in this project", "delivery_scope_unknown", 404)
            require(delivery["status"] == "sending" and delivery.get("attemptId") == request["attemptId"],
                    "This attempt is not awaiting a result; do not retry mail", "delivery_attempt_conflict", 409)
            require(isinstance(request["status"], str) and request["status"] in {"sent", "failed", "unknown"}, "Unknown transport result")
            if request["status"] == "sent":
                text(request.get("messageId"), "Gmail message ID", 300)
                require("error" not in request, "A sent receipt cannot contain an error")
            else:
                text(request.get("error"), "safe transport error", 2000)
                require("messageId" not in request, "Only a confirmed Gmail send has a message ID")
            item = {**delivery, "status": request["status"], "completedAt": utc_now(),
                    **{key: request[key] for key in ("messageId", "error") if key in request}}
            return {"deliveries": [item], "delivery": item}
        if operation == "reconcile":
            fields(request, {"idempotencyKey", "deliveryId", "attemptId", "messageId", "reason"})
            identifier(request["deliveryId"], "deliveryId")
            identifier(request["attemptId"], "attemptId")
            text(request["messageId"], "confirmed Gmail message ID", 300)
            text(request["reason"], "transport reconciliation evidence", 2000)
            delivery = deliveries.get(request["deliveryId"])
            require(delivery is not None, "Unknown delivery in this project", "delivery_scope_unknown", 404)
            require(delivery["status"] in {"sending", "unknown"} and delivery.get("attemptId") == request["attemptId"],
                    "Only the exact interrupted attempt can be reconciled", "delivery_attempt_conflict", 409)
            item = {key: value for key, value in delivery.items() if key != "error"}
            item.update(status="sent", completedAt=utc_now(), messageId=request["messageId"],
                        receiptOrigin="reconciled-gmail-send", reconciliationEvidence=request["reason"])
            return {"deliveries": [item], "delivery": item}
        if operation == "import-sent":
            fields(request, {"idempotencyKey", "snapshotDigest", "senderEmail", "recipients", "messageId", "sentAt"}, {"attachmentDigest"})
            text(request["messageId"], "Gmail message ID", 300)
            require(settings is not None, "Save settings before importing a sent receipt", "delivery_not_configured", 409)
            addresses = recipients(request["recipients"])
            require(email(request["senderEmail"]).casefold() == settings["senderEmail"].casefold(), "Receipt sender differs from saved settings")
            require({r.casefold() for r in addresses} <= {r.casefold() for r in settings["recipients"]}, "Receipt addresses differ from saved destinations")
            try:
                sent = datetime.fromisoformat(request["sentAt"].replace("Z", "+00:00"))
                require(sent.tzinfo is not None and sent <= datetime.now(timezone.utc), "Receipt time must be a past timezone-qualified timestamp")
            except (ValueError, TypeError, AttributeError):
                raise FoundryError("Receipt time must be a past timezone-qualified timestamp") from None
            book, _ = self._book(project)
            require(book.snapshot_digest == request["snapshotDigest"], "Current book differs from the sent snapshot", "delivery_snapshot_conflict", 409)
            receipt_hash = request.get("attachmentDigest")
            require(receipt_hash is None or bool(re.fullmatch(r"[a-f0-9]{64}", str(receipt_hash))), "Attachment digest requires SHA-256")
            partial_settings = {**settings, "recipients": addresses}
            data = self._queue(project, partial_settings, deliveries, book, "imported-send")
            for address in addresses:
                old_id = "delivery-" + digest({"project": project, "snapshot": book.snapshot_digest, "recipient": address.casefold()})[:32]
                old = deliveries.get(old_id)
                require(not old or (old["status"] == "sent" and old.get("messageId") == request["messageId"]),
                        "A prior delivery exists for this snapshot; reconcile its attempt instead of importing another receipt", "delivery_attempt_conflict", 409)
            # The real earlier send happened outside this queue. Preserve that
            # fact rather than inventing a historical send-started event.
            data["deliveries"] = [{**item, "status": "sent", "messageId": request["messageId"],
                                   "completedAt": request["sentAt"], "receiptOrigin": "imported-gmail-send",
                                   "sentAttachmentDigest": receipt_hash,
                                   "receiptBinding": "snapshot-and-attachment" if receipt_hash == sha(book.content) else "snapshot-only"}
                                  for item in data["deliveries"]]
            data["importedCount"] = len(data["deliveries"])
            data["queuedCount"] = 0
            return data
        raise FoundryError("Unknown delivery operation", "delivery_route_unknown", 404)

    def _attachment(self, delivery):
        value = self.db.one("SELECT * FROM story_delivery_books WHERE attachment_digest=?", (delivery["attachmentDigest"],))
        require(value and sha(value["content"]) == delivery["attachmentDigest"]
                and len(value["content"]) == value["byte_count"] == delivery["byteCount"],
                "Frozen EPUB failed verification", "delivery_integrity_failed", 409)
        return value["content"]

    def payload(self, project, delivery_id, offset=None):
        identifier(delivery_id, "deliveryId")
        require(self.replay(project)["ok"], "Delivery history failed verification", "delivery_integrity_failed", 409)
        settings, deliveries, _ = self.fold(self.events(project))
        item = deliveries.get(delivery_id)
        require(item is not None, "Unknown delivery in this project", "delivery_scope_unknown", 404)
        require(item["status"] == "sending", "Claim a queued delivery before reading its connector payload", "delivery_not_claimed", 409)
        require(settings and item["recipient"].casefold() in {r.casefold() for r in settings["recipients"]}
                and item["senderEmail"].casefold() == settings["senderEmail"].casefold()
                and (item["trigger"] != "completed-draft" or settings["automaticCompletedDrafts"]),
                "Delivery settings changed after claim; stop before contacting Gmail", "delivery_settings_changed", 409)
        content = self._attachment(item)
        metadata = {"deliveryId": delivery_id, "attemptId": item["attemptId"], "fromEmail": item["senderEmail"],
                    "to": [item["recipient"]], "subject": "The Story of Hapa — saved draft " + item["snapshotDigest"][:8],
                    "body": "The attached EPUB contains the latest saved draft queued from Hapa Wisdom Studio.\nBook snapshot: " + item["snapshotDigest"],
                    "contentType": "text/plain", "attachment": {"filename": item["filename"], "mimeType": "application/epub+zip",
                    "byteCount": len(content), "sha256": item["attachmentDigest"], "chunkBytes": CHUNK_BYTES},
                    "snapshotDigest": item["snapshotDigest"]}
        if offset is not None:
            require(type(offset) is int and 0 <= offset < len(content) and offset % CHUNK_BYTES == 0,
                    "Payload offset must be a valid 16 KiB chunk boundary")
            chunk = content[offset:offset + CHUNK_BYTES]
            metadata["chunk"] = {"offset": offset, "byteCount": len(chunk),
                                 "base64Url": base64.urlsafe_b64encode(chunk).decode("ascii"),
                                 "nextOffset": offset + len(chunk) if offset + len(chunk) < len(content) else None}
        return metadata

    def replay(self, project):
        events, failures, previous = self.events(project), [], None
        for index, event in enumerate(events, 1):
            row = self.db.one("SELECT * FROM story_delivery_events WHERE id=?", (event.get("eventId"),))
            try:
                assert event["schemaVersion"] == SCHEMA and event["projectId"] == project
                assert event["eventId"] == row["id"] == "delivery-event-" + digest({"project": project, "key": event["idempotencyKey"]})[:32]
                assert event["projectId"] == row["project_id"]
                assert event["idempotencyKey"] == row["idempotency_key"] == event["request"]["idempotencyKey"]
                assert event["recordedAt"] == row["created_at"]
                assert event["sequence"] == index == row["sequence"]
                assert event["previousDigest"] == previous == row["previous_digest"]
                assert event["requestDigest"] == row["request_digest"] == digest({"operation": event["operation"], "request": event["request"], "actorId": event["actorId"]})
                assert event["eventDigest"] == row["event_digest"] == digest({k: v for k, v in event.items() if k != "eventDigest"})
                mirror = {"eventId": event["eventId"], "eventDigest": event["eventDigest"], "sequence": index}
                assert sum(json_load(r["payload_json"], {}) == mirror for r in self.db.all(
                    "SELECT payload_json FROM events WHERE aggregate_type='story-delivery' AND aggregate_id=?", (project,))) == 1
                for item in event["data"].get("deliveries", []):
                    assert item["status"] in STATES
                    self._attachment(item)
                previous = event["eventDigest"]
            except (AssertionError, KeyError, TypeError, FoundryError):
                failures.append({"sequence": index, "code": "delivery_integrity_failed"})
        return {"ok": not failures, "projectId": project, "eventCount": len(events), "failures": failures}


def get_delivery(db, parts, query):
    store, project = KindleDelivery(db), parts[2]
    if len(parts) == 4:
        require(not query, "Delivery status accepts no query fields")
        return store.status(project)
    if len(parts) == 5 and parts[4] == "replay":
        require(not query, "Delivery replay accepts no query fields")
        return store.replay(project)
    if len(parts) == 7 and parts[4] == "deliveries" and parts[6] == "payload":
        require(not query or set(query) == {"offset"}, "Payload accepts only a chunk offset")
        offset = None
        if query:
            require(len(query["offset"]) == 1 and bool(re.fullmatch(r"[0-9]{1,9}", query["offset"][0])), "Invalid chunk offset")
            offset = int(query["offset"][0])
        return store.payload(project, parts[5], offset)
    raise FoundryError("Unknown delivery route", "delivery_route_unknown", 404)


def post_delivery(db, parts, query, body, browser_session=False):
    require(not query and len(parts) == 5, "Unknown delivery mutation route", "delivery_route_unknown", 404)
    return KindleDelivery(db).mutate(parts[2], parts[4], body,
                                     actor="human:authenticated-operator" if browser_session else "requester:authenticated-api")
