"""Finite, explicit post-commit private discovery delivery. No daemon or canon.

The existing Second Brain protocol_catalog CLI owns destination writes. Browser
requests never choose paths or executables. Receipts stay in Foundry history.
"""
from __future__ import annotations

import copy
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from .db import utc_now
from .story_foundry import StoryFoundry, FoundryError, command, record, digest, fields, identifier, text_digest
from .story_continuity import kind, record_digest
from .story_writing import payload, StoryWriting

SCHEMA = "hapa.writing-discovery-delivery.v1"
KIND = "writing-delivery-receipt"
ACTOR = "service:writing-discovery"
ROLE = "HAPA_WRITING_DISCOVERY_WORKER"
CONFIG = Path.home() / ".hapa-wisdom-studio/writing-discovery/config.json"


def fail(message, code="writing_delivery_invalid"):
    raise FoundryError(message, code, 409)


def request(value):
    fields(value, {"transactionId", "outboxId", "transactionDigest", "requestId"})
    for key in ("transactionId", "outboxId", "requestId"): identifier(value[key], key)
    if not re.fullmatch(r"[a-f0-9]{64}", str(value["transactionDigest"])): fail("Exact transaction digest required")
    return value


def receipt_id(project, req):
    return "writing-delivery-" + digest([project, req["requestId"]])[:32]


def target(records, req):
    request(req)
    tx = records.get(req["transactionId"])
    if not tx or kind(tx) != "writing-transaction" or record_digest(tx) != req["transactionDigest"]:
        fail("Transaction changed; retrieve and rebase", "writing_delivery_stale_source")
    boxes = [b for b in payload(tx)["outbox"] if b["idempotencyKey"] == req["outboxId"]]
    if len(boxes) != 1: fail("Exact saved outbox required")
    box = boxes[0]
    if box["owner"] != "hapa-second-brain": fail("This destination has no supported delivery adapter")
    ids = box["recordIds"]
    if not isinstance(ids, list) or not 1 <= len(ids) <= 32 or len(ids) != len(set(ids)):
        fail("Delivery requires 1..32 unique changed records")
    selected = {}
    for rid in ids:
        row = records.get(rid)
        if not row or row["type"] == "chapter" or kind(row) == KIND:
            fail("Delivery is for non-chapter discovery records only")
        if payload(tx)["changes"].get(rid) != record_digest(row):
            fail("A delivered change is missing or stale", "writing_delivery_stale_source")
        selected[rid] = row
    return tx, selected


def validate_receipts(current, updates, actor):
    for row in updates:
        if KIND not in {kind(row), kind(current.get(row["id"], {}))}: continue
        if actor != ACTOR or kind(row) != KIND: fail("Delivery receipts are owner-service only")
        d = row["fields"].get("delivery", {})
        fields(d, {"schemaVersion", "request", "sourcePins", "status", "attempt", "checkedAt", "documents", "error"})
        if d["schemaVersion"] != SCHEMA or d["status"] not in {"pending", "delivered", "failed"}:
            fail("Invalid owner receipt")
        request(d["request"])
        previous = current.get(row["id"])
        if previous and previous["fields"]["delivery"]["request"] != d["request"]:
            fail("Receipt identity cannot be reused for changed bytes")


def status_from_records(project, records, transaction_id, outbox_id):
    identifier(transaction_id, "transactionId"); identifier(outbox_id, "outboxId")
    tx = records.get(transaction_id)
    if not tx or kind(tx) != "writing-transaction": fail("Writing transaction is absent")
    matches = [r for r in records.values() if kind(r) == KIND and
               r["fields"]["delivery"]["request"]["transactionId"] == transaction_id and
               r["fields"]["delivery"]["request"]["outboxId"] == outbox_id]
    # A newer failed attempt must not be hidden behind an earlier acknowledgement.
    latest = max(matches, key=lambda r: (r["recordedAt"], r["id"]), default=None)
    result = {"schemaVersion": SCHEMA, "projectId": project, "transactionId": transaction_id,
              "outboxId": outbox_id, "status": "pending", "sourceFresh": False,
              "destinationFresh": None, "destinationVerification": "not-checked-now", "receipt": latest}
    boxes = [b for b in payload(tx)["outbox"] if b["idempotencyKey"] == outbox_id]
    if len(boxes) != 1: fail("Exact saved outbox required")
    req = {"transactionId": transaction_id, "outboxId": outbox_id,
           "transactionDigest": record_digest(tx), "requestId": "status"}
    try: target(records, req); result["sourceFresh"] = True
    except FoundryError as error: result["sourceError"] = error.document()
    if latest:
        d = latest["fields"]["delivery"]; result["status"] = d["status"]
        result["lastVerifiedAt"] = d["checkedAt"]
        result["sourceFresh"] = result["sourceFresh"] and d["request"]["transactionDigest"] == record_digest(tx)
        result["sourceFresh"] = result["sourceFresh"] and all(rid in records and record_digest(records[rid]) == pin for rid, pin in d["sourcePins"].items())
    return result


class WritingDelivery:
    def __init__(self, db, config_path=None):
        self.store = StoryFoundry(db)
        self.db = db
        self.config_path = Path(config_path) if config_path else CONFIG

    def records(self, project):
        return self.store._fold(self.store.events(project))["records"]

    def config(self, project):
        if os.environ.get(ROLE): fail("A discovery worker cannot orchestrate delivery")
        p = self.config_path
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 16384: fail("Owner discovery delivery is not configured")
        c = json.loads(p.read_text())
        fields(c, {"schemaVersion", "projectIds", "cliPath", "cliSha256", "database", "sourceRoot"})
        if c["schemaVersion"] != SCHEMA or project not in c["projectIds"]: fail("Project is outside the configured private delivery scope")
        for name in ("cliPath", "database", "sourceRoot"):
            path = Path(c[name])
            if not path.is_absolute() or any(q.is_symlink() for q in [path, *path.parents]): fail("Owner paths must be absolute and nonsymlinked")
        cli = Path(c["cliPath"])
        if not cli.is_file() or cli.stat().st_size > 262144 or text_digest(cli.read_text()) != c["cliSha256"]:
            fail("Owner catalog implementation changed; review its pinned revision")
        if not Path(c["database"]).is_file(): fail("Existing destination database is required")
        root = Path(c["sourceRoot"])
        if not root.is_dir(): fail("Private projection root is not installed")
        return c

    def _catalog(self, config, manifest, apply=False):
        # Two sequential bounded leaf processes at most per delivery, no retries.
        args = [sys.executable, "-I", "-B", config["cliPath"], "--db", config["database"],
                "--source-root", config["sourceRoot"], "--manifest", str(manifest), "--apply" if apply else "--check"]
        child = None
        try:
            child = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env={ROLE: "1", "LANG": "en_US.UTF-8"}, shell=False)
            out, err = child.communicate(timeout=30)
            if len(out) + len(err) > 131072: fail("Catalog response exceeds receipt bound")
            response = json.loads(out or err)
            if child.returncode not in (0, 2) or not response.get("ok"):
                fail("Scoped catalog refused delivery: " + str(response.get("error", "owner failure"))[:500], "writing_delivery_owner_failed")
            return response
        except subprocess.TimeoutExpired:
            fail("Scoped catalog timed out; reconcile the same request before retrying", "writing_delivery_timeout")
        finally:
            if child is not None and child.poll() is None:
                child.terminate()
                try: child.communicate(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill(); child.communicate(timeout=2)

    def _documents(self, project, tx, selected):
        docs = []
        for rid, row in sorted(selected.items()):
            slug = "hapa-writing-" + digest([project, rid])[:32]
            body = (f"# {row['title']}\n\nPrivate draft discovery; no canon or native-memory promotion.\n\n"
                    f"Project: `{project}`\n\nRecord: `{rid}`\n\nRecord digest: `{record_digest(row)}`\n\n"
                    f"Edition: `{payload(tx)['editionId']}`; branch: `{payload(tx)['branchId']}`\n\n"
                    f"[Current owner](http://127.0.0.1:8800/#story-foundry/{project}/continuity/{rid})\n\n"
                    f"{row['content']}\n\n## Attributed fields and references\n\n```json\n"
                    + json.dumps({"fields":row["fields"], "links":row["links"]}, ensure_ascii=False, indent=2) + "\n```\n")
            if len(body.encode()) > 262144: fail("Discovery record exceeds 256 KiB; narrow it explicitly")
            docs.append({"slug":slug, "title":row["title"][:240], "path":slug+".md", "body":body,
                         "body_sha256":text_digest(body), "recordId":rid, "recordDigest":record_digest(row)})
        if sum(len(d["body"].encode()) for d in docs) > 2*1024*1024: fail("Discovery batch exceeds 2 MiB")
        return docs

    def _files(self, config, docs, req, write):
        root = Path(config["sourceRoot"])
        manifest = {"contract":"hapa.protocol-index/v1", "owner":"hapa-wisdom-studio-writing",
                    "documents":[{k:d[k] for k in ("slug", "title", "path")} for d in docs]}
        path = root / ("manifest-" + digest(req) + ".json")
        def save(path, content, immutable=False):
            if path.is_symlink(): fail("Symlink projection refused")
            fd, name = tempfile.mkstemp(prefix=".writing-discovery-", dir=root)
            temporary = Path(name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    handle.write(content); handle.flush(); os.fsync(handle.fileno())
                if immutable:
                    try: os.link(temporary, path)
                    except FileExistsError:
                        if path.is_symlink() or path.read_text() != content: fail("Immutable discovery history collision")
                else: temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)
        if write:
            history = root / "history"; history.mkdir(exist_ok=True)
            if history.is_symlink(): fail("Symlink history refused")
            for d in docs:
                archived = history / (d["body_sha256"] + ".md")
                save(archived, d["body"], True)
                current = root / d["path"]
                save(current, d["body"])
            serialized = json.dumps(manifest, ensure_ascii=False, indent=2)
            save(path, serialized, True)
        if not path.is_file() or path.is_symlink() or path.stat().st_size > 65536 or json.loads(path.read_text()) != manifest: fail("Saved delivery manifest missing or changed")
        for d in docs:
            p = root / d["path"]
            if not p.is_file() or p.is_symlink() or p.stat().st_size > 262144 or text_digest(p.read_text()) != d["body_sha256"]:
                fail("Private discovery source changed", "writing_delivery_stale_destination")
        return path

    def _save(self, project, req, selected, state, attempt, documents=None, error=None):
        rid = receipt_id(project, req); old = self.records(project).get(rid)
        row = record({"id":rid, "type":"plan", "title":"Private discovery delivery receipt",
            "content":"Owner-service delivery evidence. This does not prove writer consumption, approval or canon.",
            "fields":{"kind":KIND, "delivery":{"schemaVersion":SCHEMA, "request":copy.deepcopy(req),
                "sourcePins":{k:record_digest(v) for k,v in selected.items()}, "status":state,
                "attempt":attempt, "checkedAt":utc_now(), "documents":documents or [], "error":error}}})
        key = rid + "-" + str(attempt) + "-" + state
        if old:
            cmd = command("record-revised", key, {"record":row, "expectedRecordDigest":record_digest(old), "reason":"Bounded owner delivery readback"})
        else:
            from .story_foundry import PACKAGE
            p = {"schemaVersion":PACKAGE, "packageId":key, "title":"Owner delivery receipt", "records":[row]}
            cmd = command("package-imported", key, {"package":p, "sourceDigest":digest(p), "actorLabel":ACTOR})
        self.store.append(project, [cmd], actor=ACTOR)

    def deliver(self, project, req):
        request(req)
        records = self.records(project); tx, selected = target(records, req)
        old = records.get(receipt_id(project, req))
        if old and old["fields"]["delivery"]["request"] != req: fail("Request identity binds different bytes")
        attempt = old["fields"]["delivery"]["attempt"] + 1 if old else 1
        # Commit durable intent before external work, including configuration failure.
        self._save(project, req, selected, "pending", attempt)
        try:
            config = self.config(project)
            lockpath = Path(config["sourceRoot"]) / ".delivery.lock"
            if lockpath.is_symlink(): fail("Symlink lock refused")
            with lockpath.open("a") as lock:
                try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError: fail("Another scoped delivery is running; reconcile then retry", "writing_delivery_busy")
                target(self.records(project), req)
                docs = self._documents(project, tx, selected)
                manifest = self._files(config, docs, req, True)
                self._catalog(config, manifest, True)
                check = self._catalog(config, manifest)
                if not check.get("fresh"): fail("Destination readback is stale", "writing_delivery_stale_destination")
                target(self.records(project), req)
                self._save(project, req, selected, "delivered", attempt, check["documents"])
        except (ValueError, OSError, subprocess.SubprocessError) as error:
            detail = error.document() if isinstance(error, FoundryError) else {"code":"writing_delivery_failed", "error":str(error)[:500]}
            self._save(project, req, selected, "failed", attempt, error=detail)
        result = self.status(project, req["transactionId"], req["outboxId"])
        result["ok"] = result["status"] == "delivered" and result["sourceFresh"]
        return result

    def status(self, project, transaction_id, outbox_id, verify=False):
        records = self.records(project)
        result = status_from_records(project, records, transaction_id, outbox_id)
        if verify:
            result["destinationVerification"] = "checked-now"
            try:
                if not result["receipt"] or not result["sourceFresh"]: fail("No current delivery receipt to verify")
                req = result["receipt"]["fields"]["delivery"]["request"]
                tx, selected = target(records, req); config = self.config(project)
                docs = self._documents(project, tx, selected)
                manifest = self._files(config, docs, req, False)
                check = self._catalog(config, manifest)
                result["destinationFresh"] = check.get("fresh", False)
                result["destinationCheck"] = check
            except (ValueError, OSError) as error:
                result["destinationFresh"] = False
                result["destinationError"] = error.document() if isinstance(error, FoundryError) else {"error":str(error)[:500]}
        return result

    def commit(self, project, body):
        fields(body, {"commitId", "basis", "commands", "deliveries"})
        identifier(body["commitId"], "commitId")
        basis = body["basis"]
        fields(basis, {"editionId", "chapterId", "branchId", "asOfSequence", "packetDigest", "recordIds", "readerCut"})
        if not isinstance(body["commands"], list) or len(body["commands"]) != 1 or body["commands"][0].get("kind") != "package-imported":
            fail("Submit one coherent writing package; semantic dispositions use the separate review route")
        if not isinstance(body["deliveries"], list) or len(body["deliveries"]) > 4: fail("At most four explicit deliveries per commit")
        if basis["readerCut"] is not None and (not isinstance(basis["readerCut"], list) or len(basis["readerCut"]) != 3 or any(type(n) != int or n < 1 for n in basis["readerCut"])):
            fail("Reader cut must be null or three positive integers")
        if type(basis["asOfSequence"]) != int or basis["asOfSequence"] < 1: fail("Exact owner sequence required")
        if not isinstance(basis["recordIds"], list) or len(basis["recordIds"]) > 2000 or any(not isinstance(rid, str) for rid in basis["recordIds"]): fail("Basis recordIds must be an explicit bounded list")
        packet = StoryWriting(self.db).packet(project, basis["editionId"], basis["chapterId"],
            record_ids=basis["recordIds"], as_of=basis["asOfSequence"], cut=tuple(basis["readerCut"]) if basis["readerCut"] else None, branch_id=basis["branchId"])
        if packet["packetDigest"] != basis["packetDigest"]: fail("Packet digest does not match its exact retrieval parameters", "writing_packet_mismatch")
        updates = body["commands"][0]["data"]["package"]["records"]
        normalized = [record(r) for r in updates]
        for r in normalized:
            if kind(r) == KIND: fail("Client cannot submit owner delivery receipts")
            if kind(r) == "writing-knowledge-proposal" and payload(r)["reviewStatus"] != "pending": fail("Semantic approval requires the separate human review route")
        txs = [r for r in normalized if kind(r) == "writing-transaction"]
        if not txs or any(payload(t)["chapterId"] != basis["chapterId"] or payload(t)["editionId"] != basis["editionId"] or payload(t)["branchId"] != basis["branchId"] for t in txs): fail("Writing transactions must bind the packet chapter, edition and branch")
        for tx in txs:
            if not all(payload(tx)["inputPins"].get(rid) == pin for rid,pin in packet["recordPins"].items()): fail("Transaction must pin every record in the consumed author packet")
            if any(payload(tx)["changes"].get(r["id"]) != record_digest(r) for r in normalized if kind(r) != "writing-transaction"):
                fail("Transaction changes must bind all resulting records in the coherent package")
        merged = {**self.records(project), **{r["id"]:r for r in normalized}}
        total = 0; seen = set()
        for req in body["deliveries"]:
            tx, selected = target(merged, req)
            if tx["id"] not in {r["id"] for r in txs}: fail("Deliver only a transaction in this package")
            if req["requestId"] in seen: fail("Duplicate delivery request")
            seen.add(req["requestId"]); total += len(selected)
        if total > 32: fail("Commit delivery budget is 32 explicit records")
        # Atomic CAS against the packet tail. Exact retries deduplicate both events.
        guard = command("checkpoint-added", "writing-commit-"+body["commitId"], {
            "label":"Writer packet consumption declaration", "summary":digest(body),
            "nextAction":"Verify source commit, delivery and fresh next packet; declaration alone is not cognition proof.",
            "recordIds":[], "expectedTailDigest":packet["tail"]["digest"]})
        committed = self.store.append(project, [guard, *body["commands"]], actor="requester:writer-integration")
        deliveries = []
        for req in body["deliveries"]:
            try: deliveries.append(self.deliver(project, req))
            except (ValueError, OSError) as error:
                deliveries.append({"ok":False, "request":req, "error":error.document() if isinstance(error, FoundryError) else str(error)[:500]})
        return {"ok":all(d.get("ok") for d in deliveries), "sourceCommitted":True, "commit":committed,
                "deliveries":deliveries, "packetDigest":basis["packetDigest"],
                "nextAction":"Retrieve and actually consume a fresh owner packet before dependent writing."}
