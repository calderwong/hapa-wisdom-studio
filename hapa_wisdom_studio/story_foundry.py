"""Native story planning, fiction drafts and correspondence in Studio custody.

This writer imports authored material; it does not execute a model or worker.
Every package, revision, note, answer and checkpoint remains append-only.
"""
from __future__ import annotations

import copy
import difflib
import hashlib
import re
from typing import Any

from .db import Database, json_dump, json_load, utc_now
from .critique_journal import public_material

PACKAGE = "hapa.story-foundry-package.v1"
COMMAND = "hapa.story-foundry-command.v1"
EVENT = "hapa.story-foundry-event.v1"
HUMAN = "human:authenticated-operator"
TYPES = {"plan", "act", "chapter", "character", "song", "lore", "concept", "question", "critique", "source", "checkpoint"}
STATUSES = {"planned", "drafting", "drafted", "reviewed", "needs-revision", "open", "answered", "reference"}
WRITTEN = {"drafted", "reviewed", "needs-revision"}
AUTHORITY = {"owner": "hapa-wisdom-studio", "custody": "local-append-only-sqlite",
             "disposition": "authored-fiction-and-planning", "acceptedHeadMutationPerformed": False,
             "canonMutationPerformed": False, "providerInvocationPerformed": False,
             "backgroundWorkerStarted": False, "avatarParticipation": "not-invoked"}


class FoundryError(ValueError):
    def __init__(self, message: str, code: str = "foundry_contract_invalid", status: int = 400):
        self.code, self.status = code, status
        super().__init__(message)

    def document(self):
        return {"ok": False, "code": self.code, "error": str(self)}


def digest(value):
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def text_digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def text(value, name, limit=20000, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise FoundryError(f"{name} requires {'bounded' if empty else 'nonempty bounded'} text")
    return value


def identifier(value, name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,199}", text(value, name, 200)):
        raise FoundryError(f"{name} must be an opaque identifier")
    return value


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= set(value) or set(value) - set(required) - set(optional):
        raise FoundryError("Object fields do not match the Story Foundry contract")


def record(value):
    fields(value, {"id", "type", "title", "content"}, {"status", "order", "fields", "links"})
    result = {"status": "reference", "order": 0, "fields": {}, "links": [], **copy.deepcopy(value)}
    identifier(result["id"], "record id")
    text(result["title"], "record title", 500)
    text(result["content"], "record content", 4 * 1024 * 1024, empty=True)
    if not isinstance(result["type"], str) or not isinstance(result["status"], str) or result["type"] not in TYPES or result["status"] not in STATUSES:
        raise FoundryError("Unknown record type or status")
    if type(result["order"]) is not int or not 0 <= result["order"] <= 100000:
        raise FoundryError("Record order must be a nonnegative integer")
    if not isinstance(result["fields"], dict) or len(json_dump(result["fields"])) > 1024 * 1024:
        raise FoundryError("Record fields must be a bounded object")
    if not isinstance(result["links"], list) or len(result["links"]) > 1000:
        raise FoundryError("Record links must be a bounded array")
    for link in result["links"]:
        identifier(link, "linked record")
    prerequisites = result["fields"].get("prerequisites", [])
    if not isinstance(prerequisites, list) or len(prerequisites) > 1000:
        raise FoundryError("prerequisites must be an array of record IDs")
    for prerequisite in prerequisites:
        identifier(prerequisite, "prerequisite")
    if result["type"] == "chapter":
        if result["order"] < 1:
            raise FoundryError("Chapters require a positive linear order")
        if result["status"] in WRITTEN and not result["content"].strip():
            raise FoundryError("A written chapter requires actual prose")
    if result["type"] == "question" and result["status"] == "answered":
        raise FoundryError("Question answers come from saved human answer events, not an imported status")
    public_material(result)
    return result


def command(kind, key, data):
    return {"schemaVersion": COMMAND, "kind": kind, "idempotencyKey": key, "data": data}


class StoryFoundry:
    def __init__(self, db: Database):
        self.db = db
        db.connection.executescript("""
        CREATE TABLE IF NOT EXISTS story_foundry_events (
          id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
          sequence INTEGER NOT NULL CHECK(sequence>0), idempotency_key TEXT NOT NULL,
          request_digest TEXT NOT NULL, previous_digest TEXT, event_digest TEXT NOT NULL,
          payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
          UNIQUE(project_id,sequence), UNIQUE(project_id,idempotency_key));
        CREATE TRIGGER IF NOT EXISTS story_foundry_no_update
        BEFORE UPDATE ON story_foundry_events BEGIN
          SELECT RAISE(ABORT, 'Story Foundry is append-only'); END;
        CREATE TRIGGER IF NOT EXISTS story_foundry_no_delete
        BEFORE DELETE ON story_foundry_events BEGIN
          SELECT RAISE(ABORT, 'Story Foundry is append-only'); END;
        """)

    def _project(self, project_id):
        identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise FoundryError("Unknown Studio project", "foundry_scope_unknown", 404)

    def events(self, project_id):
        self._project(project_id)
        return [json_load(r["payload_json"], {}) for r in self.db.all(
            "SELECT payload_json FROM story_foundry_events WHERE project_id=? ORDER BY sequence", (project_id,))]

    def _fold(self, events):
        records, history, notes, answers, packages, checkpoints, completions = {}, {}, [], {}, [], [], []
        for event in events:
            data, kind = event["data"], event["kind"]
            updates = []
            if kind == "package-imported":
                package = data["package"]
                packages.append({"packageId": package["packageId"], "title": package["title"],
                                 "summary": package.get("summary", ""), "eventId": event["eventId"],
                                 "recordedAt": event["recordedAt"], "actorId": event["actorId"],
                                 "actorLabel": data["actorLabel"], "sourceDigest": data["sourceDigest"],
                                 "recordCount": len(package["records"]), "sources": package.get("sources", [])})
                updates = package["records"]
            elif kind == "record-revised":
                updates = [data["record"]]
            elif kind in {"note-added", "answer-added"}:
                item = {**data, "eventId": event["eventId"], "recordedAt": event["recordedAt"], "actorId": event["actorId"]}
                if kind == "note-added":
                    notes.append(item)
                else:
                    answers.setdefault(data["recordId"], []).append(item)
            elif kind == "checkpoint-added":
                checkpoints.append({**data, "eventId": event["eventId"], "recordedAt": event["recordedAt"], "actorId": event["actorId"]})
            elif kind == "draft-completed":
                completions.append({**data, "eventId": event["eventId"], "recordedAt": event["recordedAt"], "actorId": event["actorId"]})
            incoming = {r["id"]: record(r) for r in updates}
            for raw in updates:
                current = record(raw)
                prior = records.get(current["id"])
                if prior and prior["recordDigest"] == digest(current):
                    continue
                revision = {**current, "recordDigest": digest(current), "contentDigest": text_digest(current["content"]),
                            "revisionId": event["eventId"], "revisionNumber": len(history.get(current["id"], [])) + 1,
                            "actorId": event["actorId"], "recordedAt": event["recordedAt"],
                            "wordCount": len(current["content"].split()),
                            "prerequisiteDigests": {key: digest(incoming[key]) if key in incoming else records[key]["recordDigest"]
                                                    for key in current["fields"].get("prerequisites", []) if key in incoming or key in records}}
                records[current["id"]] = revision
                history.setdefault(current["id"], []).append(revision)
        return {"records": records, "history": history, "notes": notes, "answers": answers,
                "packages": packages, "checkpoints": checkpoints, "completions": completions}

    def _completion_basis(self, project_id, prior):
        from .story_foundry_epub import build_epub
        model = self._fold(prior)
        from .story_continuity import completion_issues
        continuity_blockers = completion_issues(model["records"])
        if continuity_blockers:
            raise FoundryError(continuity_blockers[0]["message"], "continuity_completion_not_ready", 409)
        chapters = [r for r in model["records"].values() if r["type"] == "chapter"]
        if not chapters or any(r["status"] not in WRITTEN or not r["content"].strip() or any(
                model["records"].get(key, {}).get("recordDigest") != pinned for key, pinned in r["prerequisiteDigests"].items()) for r in chapters):
            raise FoundryError("Finish every planned chapter and resolve changed prerequisites before marking the draft complete.",
                               "foundry_completion_incomplete", 409)
        projection = {"projectId": project_id, "title": model["packages"][-1]["title"],
                      "records": sorted(model["records"].values(), key=lambda r: (r["order"], r["id"]))}
        book = build_epub(projection)
        return {"label": "Completed draft", "expectedTailDigest": prior[-1]["eventDigest"],
                "snapshotDigest": book.snapshot_digest, "chapterDigests": {r["id"]: r["recordDigest"] for r in chapters}}

    def completion_template(self, project_id):
        # One read snapshot: a concurrent save cannot mix tail and chapter heads.
        self.db.connection.execute("SAVEPOINT foundry_completion_read")
        try:
            if not self.replay(project_id)["ok"]:
                raise FoundryError("Foundry history failed verification", "foundry_integrity_failed", 409)
            prior = self.events(project_id)
            basis = self._completion_basis(project_id, prior)
            records = self._fold(prior)["records"]
            return {"schemaVersion": "hapa.story-foundry-completion-template.v1", "projectId": project_id,
                    "data": basis, "chapterCount": len(basis["chapterDigests"]),
                    "wordCount": sum(records[key]["wordCount"] for key in basis["chapterDigests"])}
        finally:
            self.db.connection.execute("RELEASE foundry_completion_read")

    def complete(self, project_id, request, actor="requester:local-cli"):
        fields(request, {"idempotencyKey", "data"})
        return self.append(project_id, [command("draft-completed", request["idempotencyKey"], request["data"])], actor)

    @staticmethod
    def _completion_status(completion, project_id, title, items):
        if not completion:
            return None
        from .story_foundry_epub import book_snapshot
        result = copy.deepcopy(completion)
        result["current"] = result["chapterDigests"] == {r["id"]: r["recordDigest"] for r in items if r["type"] == "chapter"} and result["snapshotDigest"] == book_snapshot(
            {"projectId": project_id, "title": title, "records": items})
        return result

    def _validate(self, request, actor, prior):
        fields(request, {"schemaVersion", "kind", "idempotencyKey", "data"})
        if request["schemaVersion"] != COMMAND:
            raise FoundryError("Unsupported Story Foundry command version")
        identifier(request["idempotencyKey"], "idempotencyKey")
        text(actor, "authenticated actor", 300)
        data, kind = request["data"], request["kind"]
        public_material(data)
        model = self._fold(prior)
        current = model["records"]
        if kind == "package-imported":
            fields(data, {"package", "sourceDigest", "actorLabel"})
            package = data["package"]
            fields(package, {"schemaVersion", "packageId", "title", "records"}, {"summary", "sources", "expectedRecordDigests"})
            if package["schemaVersion"] != PACKAGE:
                raise FoundryError("Unsupported Story Foundry package")
            identifier(package["packageId"], "packageId")
            text(package["title"], "package title", 500)
            text(package.get("summary", ""), "summary", 100000, empty=True)
            text(data["actorLabel"], "actorLabel", 500)
            if not re.fullmatch(r"[a-f0-9]{64}", str(data["sourceDigest"])):
                raise FoundryError("Package sourceDigest requires SHA-256")
            if not isinstance(package["records"], list) or not 1 <= len(package["records"]) <= 2000:
                raise FoundryError("Import 1–2000 records per package; later packages may extend the work")
            updates = [record(r) for r in package["records"]]
            expected = package.get("expectedRecordDigests", {})
            if not isinstance(expected, dict):
                raise FoundryError("expectedRecordDigests must be an object")
            for update in updates:
                old = current.get(update["id"])
                if old and old["recordDigest"] != digest(update):
                    if update["id"] in expected and expected[update["id"]] != old["recordDigest"]:
                        raise FoundryError("Package was based on a stale record revision", "foundry_stale_revision", 409)
                    if old["actorId"] == HUMAN and expected.get(update["id"]) != old["recordDigest"]:
                        raise FoundryError("A human revised this record; bind its current digest before replacing it", "foundry_human_revision_conflict", 409)
            ids = [r["id"] for r in updates]
            if len(ids) != len(set(ids)):
                raise FoundryError("Duplicate record IDs in one package")
            if any(p["packageId"] == package["packageId"] for p in model["packages"]):
                raise FoundryError("Package ID already exists; use an exact retry or a new revision ID", "foundry_conflict", 409)
            sources = package.get("sources", [])
            if not isinstance(sources, list) or len(sources) > 10000:
                raise FoundryError("sources must be a bounded array")
            for source in sources:
                fields(source, {"label", "sha256", "path"})
                text(source["label"], "source label", 500)
                text(source["path"], "inert source reference", 4000)
                if not re.fullmatch(r"[a-f0-9]{64}", str(source["sha256"])):
                    raise FoundryError("Each source requires its SHA-256")
        elif kind == "record-revised":
            fields(data, {"record", "expectedRecordDigest", "reason"})
            revised = record(data["record"])
            previous = current.get(revised["id"])
            if not previous or previous["recordDigest"] != data["expectedRecordDigest"]:
                raise FoundryError("This record changed; reload before saving your revision", "foundry_stale_revision", 409)
            text(data["reason"], "revision reason")
            updates = [revised]
        elif kind in {"note-added", "answer-added"}:
            fields(data, {"recordId", "body", "supersedesEventId"} | ({"questionRecordDigest"} if kind == "answer-added" else set()), {"replyToEventId"})
            if data["recordId"] is not None and data["recordId"] not in current:
                raise FoundryError("Discussion target is outside this project", "foundry_scope_unknown", 404)
            text(data["body"], "message", 100000)
            if kind == "answer-added":
                if actor != HUMAN:
                    raise FoundryError("Personal answers require the signed-in human browser session", "foundry_human_required", 403)
                if current.get(data["recordId"], {}).get("type") != "question":
                    raise FoundryError("Answers must bind an actual question")
                if data["questionRecordDigest"] != current[data["recordId"]]["recordDigest"]:
                    raise FoundryError("The question changed; reload before answering", "foundry_stale_revision", 409)
                old = model["answers"].get(data["recordId"], [])
                if data["supersedesEventId"] != (old[-1]["eventId"] if old else None):
                    raise FoundryError("Answer changed; reload to preserve its latest revision", "foundry_stale_revision", 409)
            elif data["supersedesEventId"] is not None:
                old = next((n for n in model["notes"] if n["eventId"] == data["supersedesEventId"]), None)
                if not old or old["actorId"] != actor or old["recordId"] != data["recordId"]:
                    raise FoundryError("A note correction must reference your own note on this record")
                if any(n["supersedesEventId"] == old["eventId"] for n in model["notes"]):
                    raise FoundryError("Note already revised; reload", "foundry_stale_revision", 409)
            if data.get("replyToEventId"):
                reply = next((n for n in model["notes"] if n["eventId"] == data["replyToEventId"]), None)
                if not reply or reply["recordId"] != data["recordId"]:
                    raise FoundryError("Reply must bind a discussion on the same record")
            return
        elif kind == "draft-completed":
            fields(data, {"label", "expectedTailDigest", "snapshotDigest", "chapterDigests"})
            text(data["label"], "completion label", 500)
            if not prior or data["expectedTailDigest"] != prior[-1]["eventDigest"]:
                raise FoundryError("The writing room changed; refresh the completion preview before finishing this draft", "foundry_stale_revision", 409)
            basis = self._completion_basis(prior[-1]["projectId"], prior)
            if data["snapshotDigest"] != basis["snapshotDigest"] or data["chapterDigests"] != basis["chapterDigests"]:
                raise FoundryError("Completion must bind every exact current chapter and book snapshot", "foundry_completion_snapshot_changed", 409)
            return
        elif kind == "checkpoint-added":
            fields(data, {"label", "summary", "nextAction", "recordIds", "expectedTailDigest"})
            for key in ["label", "summary", "nextAction"]:
                text(data[key], key)
            if not isinstance(data["recordIds"], list) or any(i not in current for i in data["recordIds"]):
                raise FoundryError("Checkpoint records must exist in this project")
            if data["expectedTailDigest"] != (prior[-1]["eventDigest"] if prior else None):
                raise FoundryError("Checkpoint basis changed; reload", "foundry_stale_revision", 409)
            return
        else:
            raise FoundryError("Unknown Story Foundry command kind")
        merged = {**current, **{r["id"]: r for r in updates}}
        for item in updates:
            if item["id"] in current and current[item["id"]]["type"] != item["type"]:
                raise FoundryError("Record type is stable across revisions")
            for link in item["links"]:
                if link not in merged:
                    raise FoundryError(f"Unresolved record link: {link}")
        from .story_continuity import validate_updates
        validate_updates(self.db, current, merged, updates,
                         data["package"].get("expectedRecordDigests", {}) if kind == "package-imported"
                         else {data["record"]["id"]: data["expectedRecordDigest"]})
        from .story_writing import validate_updates as validate_writing_updates
        validate_writing_updates(current, merged, updates,
                                 data["package"].get("expectedRecordDigests", {}) if kind == "package-imported"
                                 else {data["record"]["id"]: data["expectedRecordDigest"]}, actor)
        chapters = [r for r in merged.values() if r["type"] == "chapter"]
        if len({c["order"] for c in chapters}) != len(chapters):
            raise FoundryError("Chapter order must be unique")
        for chapter in chapters:
            for prerequisite in chapter["fields"].get("prerequisites", []):
                previous = merged.get(prerequisite)
                if not previous or previous["type"] != "chapter" or previous["order"] >= chapter["order"]:
                    raise FoundryError("Chapter prerequisites must name earlier chapters")

    def append(self, project_id, requests, actor="requester:local-cli"):
        self._project(project_id)
        if not isinstance(requests, list) or not 1 <= len(requests) <= 1000:
            raise FoundryError("Submit 1–1000 commands")
        completion_requests = [i for i, request in enumerate(requests) if isinstance(request, dict) and request.get("kind") == "draft-completed"]
        if completion_requests and completion_requests != [len(requests) - 1]:
            raise FoundryError("A batch may mark the draft complete once, as its final command")
        delivery_store = None
        if completion_requests:
            from .kindle_delivery import KindleDelivery
            # Both schemas initialize before BEGIN; executescript otherwise
            # commits SQLite's active transaction and breaks atomic custody.
            delivery_store = KindleDelivery(self.db)
        ids, appended, delivery = [], 0, None
        with self.db.transaction() as cx:
            prior = self.events(project_id)
            for request in requests:
                fields(request, {"schemaVersion", "kind", "idempotencyKey", "data"})
                identity = digest({"request": request, "actorId": actor})
                existing = cx.execute("SELECT * FROM story_foundry_events WHERE project_id=? AND idempotency_key=?",
                                      (project_id, request["idempotencyKey"])).fetchone()
                if existing:
                    if existing["request_digest"] != identity:
                        raise FoundryError("Idempotency key binds different content or actor", "foundry_conflict", 409)
                    ids.append(existing["id"])
                    if request["kind"] == "draft-completed":
                        delivery = delivery_store.queue_completion(project_id, existing["id"], actor)
                    continue
                self._validate(request, actor, prior)
                event_id = "foundry-" + digest({"project": project_id, "key": request["idempotencyKey"]})[:32]
                event = {"schemaVersion": EVENT, "eventId": event_id, "projectId": project_id,
                         "sequence": len(prior) + 1, "previousDigest": prior[-1]["eventDigest"] if prior else None,
                         "idempotencyKey": request["idempotencyKey"], "requestDigest": identity,
                         "kind": request["kind"], "data": copy.deepcopy(request["data"]),
                         "actorId": actor, "recordedAt": utc_now(), "authority": AUTHORITY}
                event["eventDigest"] = digest(event)
                cx.execute("INSERT INTO story_foundry_events VALUES (?,?,?,?,?,?,?,?,?)",
                           (event_id, project_id, event["sequence"], request["idempotencyKey"], identity,
                            event["previousDigest"], event["eventDigest"], json_dump(event), event["recordedAt"]))
                self.db.append_event("foundry." + request["kind"], "story-foundry", project_id,
                                     {"eventId": event_id, "eventDigest": event["eventDigest"], "sequence": event["sequence"]},
                                     actor_id=actor, connection=cx)
                prior.append(event)
                ids.append(event_id)
                appended += 1
                if request["kind"] == "draft-completed":
                    delivery = delivery_store.queue_completion(project_id, event_id, actor)
        result = {"ok": True, "appended": appended, "deduplicated": len(ids) - appended,
                  "eventIds": ids, "authority": AUTHORITY}
        if completion_requests:
            projection = self.projection(project_id, full=True)
            completed = next(item for item in projection["completions"] if item["eventId"] == ids[-1])
            result["completion"] = self._completion_status(completed, project_id, projection["title"], projection["records"])
            result["delivery"] = delivery
        return result

    def projection(self, project_id, full=False):
        events = self.events(project_id)
        model = self._fold(events)
        items = sorted(model["records"].values(), key=lambda r: (r["order"], r["id"]))
        chapters = [r for r in items if r["type"] == "chapter"]
        for chapter in chapters:
            chapter["stalePrerequisites"] = [key for key, pinned in chapter.get("prerequisiteDigests", {}).items()
                                              if model["records"].get(key, {}).get("recordDigest") != pinned]
        written = [r for r in chapters if r["status"] in WRITTEN and r["content"].strip()]
        next_chapter = next((r for r in chapters if r not in written or r["stalePrerequisites"]), None)
        blockers = [p for p in (next_chapter or {}).get("fields", {}).get("prerequisites", [])
                    if p not in {r["id"] for r in written}]
        def compact(r):
            result = {k: v for k, v in r.items() if k not in {"content", "fields"}}
            result["fields"] = {k: v for k, v in r["fields"].items()
                                if k in {"act", "pov", "songIds", "conceptIds", "characterIds", "loreIds", "prerequisites", "summary", "nextAction",
                                         "graphGroup", "kind", "truthLabel", "chapterIds", "sourceIds", "relationships"}
                                and (k != "relationships" or r["fields"].get("graphGroup")
                                     or isinstance(v, list) and any(isinstance(e, dict) and "targetId" in e for e in v))
                                and len(json_dump(v)) <= 10000}
            map_fields = {"graphGroup", "kind", "truthLabel", "conceptIds", "songIds", "characterIds", "chapterIds", "sourceIds", "loreIds", "relationships"}
            omitted = sorted(k for k in r["fields"] if k in map_fields and len(json_dump(r["fields"][k])) > 10000
                             and (k != "relationships" or r["fields"].get("graphGroup")))
            if omitted:
                result["mapMetadataOmitted"] = omitted
            return result
        open_questions = [r["id"] for r in items if r["type"] == "question" and (not model["answers"].get(r["id"]) or model["answers"][r["id"]][-1].get("questionRecordDigest") != r["recordDigest"])]
        completion = self._completion_status(model["completions"][-1], project_id, model["packages"][-1]["title"], items) if model["completions"] else None
        return {"schemaVersion": "hapa.story-foundry-projection.v1", "projectId": project_id, "authority": AUTHORITY,
                "title": model["packages"][-1]["title"] if model["packages"] else "Story Foundry",
                "summary": model["packages"][-1]["summary"] if model["packages"] else "",
                "records": items if full else [compact(r) for r in items], "packages": model["packages"],
                "notes": model["notes"], "answers": model["answers"], "checkpoints": model["checkpoints"],
                "completions": model["completions"], "completion": completion,
                "counts": {"records": len(items), "chapters": len(chapters), "writtenChapters": len(written),
                           "draftWords": sum(r["wordCount"] for r in written), "openQuestions": len(open_questions),
                           "characters": sum(r["type"] == "character" for r in items), "notes": len(model["notes"])},
                "pipeline": {"mode": "manual-checkpointed", "workerRunning": False,
                             "lastWrittenChapter": compact(written[-1]) if written else None,
                             "nextChapter": compact(next_chapter) if next_chapter else None,
                             "unresolvedPrerequisites": blockers, "openQuestionIds": open_questions,
                             "ready": bool(next_chapter) and not blockers,
                             "staleChapterIds": [r["id"] for r in chapters if r["stalePrerequisites"]],
                             "completeDraft": bool(chapters) and len(written) == len(chapters) and not any(r["stalePrerequisites"] for r in chapters)},
                "tail": {"sequence": len(events), "digest": events[-1]["eventDigest"]} if events else None}

    def detail(self, project_id, record_id):
        model = self._fold(self.events(project_id))
        if record_id not in model["records"]:
            raise FoundryError("Record is outside this project", "foundry_scope_unknown", 404)
        history = model["history"][record_id]
        comparisons = []
        for before, after in zip(history, history[1:]):
            comparisons.append({"beforeRevisionId": before["revisionId"], "afterRevisionId": after["revisionId"],
                                "diff": "".join(difflib.unified_diff(before["content"].splitlines(True), after["content"].splitlines(True),
                                                                   fromfile=f"revision-{before['revisionNumber']}", tofile=f"revision-{after['revisionNumber']}"))})
        return {"projectId": project_id, "record": model["records"][record_id], "history": history, "comparisons": comparisons,
                "notes": [n for n in model["notes"] if n["recordId"] == record_id], "answers": model["answers"].get(record_id, [])}

    def replay(self, project_id):
        self._project(project_id)
        prior, failures = [], []
        rows = self.db.all("SELECT * FROM story_foundry_events WHERE project_id=? ORDER BY sequence", (project_id,))
        mirrors = [json_load(r["payload_json"], {}) for r in self.db.all(
            "SELECT payload_json FROM events WHERE aggregate_type='story-foundry' AND aggregate_id=?", (project_id,))]
        for row in rows:
            try:
                event = json_load(row["payload_json"], {})
                request = command(event["kind"], event["idempotencyKey"], event["data"])
                self._validate(request, event["actorId"], prior)
                assert event["schemaVersion"] == EVENT and event["authority"] == AUTHORITY
                assert event["sequence"] == row["sequence"] == len(prior) + 1
                assert event["projectId"] == row["project_id"] == project_id
                assert event["eventId"] == row["id"] == "foundry-" + digest({"project": project_id, "key": event["idempotencyKey"]})[:32]
                assert event["eventDigest"] == row["event_digest"] == digest({k: v for k, v in event.items() if k != "eventDigest"})
                assert event["requestDigest"] == row["request_digest"] == digest({"request": request, "actorId": event["actorId"]})
                assert event["previousDigest"] == row["previous_digest"] == (prior[-1]["eventDigest"] if prior else None)
                assert event["recordedAt"] == row["created_at"] and event["idempotencyKey"] == row["idempotency_key"]
                assert mirrors.count({"eventId": event["eventId"], "eventDigest": event["eventDigest"], "sequence": event["sequence"]}) == 1
                prior.append(event)
            except (AssertionError, ValueError, KeyError, TypeError):
                failures.append(row["id"])
        return {"ok": not failures, "projectId": project_id, "eventCount": len(rows), "failures": failures,
                "tailDigest": prior[-1]["eventDigest"] if prior else None, "projectionRebuiltFromEvents": True,
                "authority": AUTHORITY}
