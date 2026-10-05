"""Prospective writing checkpoints and proposal-aware author retrieval.

Uses only Story Foundry records/events. No extraction, inference, external
delivery, new grants, workers, manuscript acceptance or canon promotion.
"""
from __future__ import annotations

import copy

from .story_foundry import FoundryError, HUMAN, AUTHORITY, fields, record, digest, text, identifier
from .story_continuity import (StoryContinuity, kind, data, record_digest, reader,
                               evidence, _evidence_issues, scene_issues, replay_state, reader_records, visible)

SCHEMA = "hapa.write-time-knowledge.v1"
KINDS = {"writing-policy", "writing-knowledge-proposal", "writing-transaction"}
DOMAINS = {"characters", "scenes", "events", "plots", "items", "locations",
           "relationships", "knowledge", "mechanics", "chronology", "sources", "memory"}


def payload(r):
    return r["fields"]["writing"]


def fail(message, code="writing_contract_invalid"):
    raise FoundryError(message, code, 409)


def pins(value, records, name):
    if not isinstance(value, dict) or len(value) > 2000:
        fail(name + " must be an explicit bounded record/digest map")
    for rid, pin in value.items():
        identifier(rid, "recordId")
        if rid not in records or record_digest(records[rid]) != pin:
            fail(name + " contains a missing or changed record: " + rid, "writing_stale_dependency")


def validate_updates(current, merged, updates, expected, actor):
    """Runs in the same owner transaction as every generic import/revision.

    Opt-in applies to later chapter changes, never retroactively to old books.
    A blocked checkpoint may save incomplete work, but may not claim readiness.
    """
    by_id = {r["id"]: r for r in updates}
    from .story_writing_delivery import validate_receipts
    validate_receipts(current, updates, actor)
    for r in updates:
        k = kind(r)
        if kind(current.get(r["id"], {})) in KINDS and k != kind(current[r["id"]]):
            fail("Writing controls cannot be removed by changing their kind")
        if k not in KINDS:
            continue
        if r["type"] != "plan": fail("Writing controls use native plan records")
        d = payload(r)
        common = {"schemaVersion", "editionId", "branchId"}
        required = {
            "writing-policy": {"mode", "activationChapterDigests", "reason"},
            "writing-knowledge-proposal": {"reviewStatus", "reason", "targets", "evidence", "sourcePins", "requiredForContinuation", "provenance"},
            "writing-transaction": {"chapterId", "chapterDigest", "checkpointIds", "inputPins", "changes", "coverage", "proposalIds", "status", "review", "outbox"},
        }[k]
        fields(d, common | required)
        if d["schemaVersion"] != SCHEMA: fail("Unknown writing contract")
        identifier(d["editionId"], "editionId"); identifier(d["branchId"], "branchId")
        edition = merged.get(d["editionId"])
        if not edition or kind(edition) != "continuity-edition": fail("Writing controls need an existing edition")
        old = current.get(r["id"])
        if old:
            if kind(old) != k or payload(old)["editionId"] != d["editionId"] or payload(old)["branchId"] != d["branchId"]:
                fail("Writing identity is stable; create a separate branch record")
            if record_digest(old) != record_digest(r) and expected.get(r["id"]) != record_digest(old):
                fail("Writing correction needs its exact prior digest", "writing_stale_revision")
        if k == "writing-policy":
            if d["mode"] != "prospective-required": fail("Only explicit prospective opt-in is supported")
            text(d["reason"], "reason")
            if old and d != payload(old): fail("Activation is immutable; append a separate policy instead")
            if not old:
                chapters = {cid for b in data(edition)["books"] for cid in b["chapterIds"]}
                if set(d["activationChapterDigests"]) != chapters: fail("Activation must pin every current edition chapter")
                pins(d["activationChapterDigests"], current, "activationChapterDigests")
                if any(cid in by_id and record_digest(by_id[cid]) != d["activationChapterDigests"][cid] for cid in chapters):
                    fail("Activate against saved chapters before changing prose")
        elif k == "writing-knowledge-proposal":
            if d["reviewStatus"] not in {"pending", "accepted-draft", "rejected"}: fail("Unknown proposal review status")
            if type(d["requiredForContinuation"]) is not bool: fail("Continuation requirement must be explicit")
            text(d["reason"], "proposal reason"); evidence(d["evidence"])
            if not isinstance(d["provenance"], dict): fail("Proposal provenance must be an attributed object")
            group = d["provenance"].get("reviewGroupIds", [])
            if not isinstance(group, list) or len(group) > 100 or len(group) != len(set(group)): fail("Proposal review group must be a bounded unique ID list")
            for pid in group: identifier(pid, "review group proposal")
            if group and r["id"] not in group: fail("A review group includes the proposal itself")
            if not d["evidence"] or _evidence_issues(d["evidence"], merged, r["id"]): fail("Proposal needs exact current source evidence", "writing_evidence_stale")
            pins(d["sourcePins"], merged, "sourcePins")
            if not isinstance(d["provenance"], dict) or not d["provenance"]: fail("Proposal needs source-cut provenance")
            if not isinstance(d["targets"], list) or not 1 <= len(d["targets"]) <= 200: fail("Proposal needs explicit targets")
            target_ids = set()
            for target in d["targets"]:
                fields(target, {"recordId", "expectedDigest", "proposedRecord"})
                rid = target["recordId"]; proposed = record(target["proposedRecord"])
                if rid in target_ids or proposed["id"] != rid: fail("Duplicate or mismatched proposal target")
                target_ids.add(rid)
                if rid not in current or record_digest(current[rid]) != target["expectedDigest"]:
                    fail("Proposal target changed; review and rebase explicitly", "writing_stale_target")
                if proposed["type"] == "chapter": fail("Knowledge proposals cannot change manuscript prose")
                # Validate syntax now; semantic progression is checked at review/apply.
                from .story_continuity import validate_record
                validate_record(proposed)
                if d["reviewStatus"] == "accepted-draft":
                    if rid not in by_id or record_digest(by_id[rid]) != record_digest(proposed):
                        fail("Accept a proposal together with its exact target revisions")
            if d["reviewStatus"] != "pending":
                if actor != HUMAN: fail("Semantic disposition requires the authenticated human review route", "writing_human_review_required")
                if not old or payload(old)["reviewStatus"] != "pending": fail("Disposition must review a saved pending proposal")
                previous = copy.deepcopy(payload(old)); previous["reviewStatus"] = d["reviewStatus"]
                if previous != d: fail("Review the exact saved proposal; revisions require a new pending proposal first")
                group = d["provenance"].get("reviewGroupIds", [])
                if d["reviewStatus"] == "accepted-draft" and group:
                    if not isinstance(group, list) or r["id"] not in group or len(group) != len(set(group)): fail("Review group must enumerate unique saved proposal IDs including itself")
                    for pid in group:
                        peer = by_id.get(pid)
                        if not peer or kind(peer) != "writing-knowledge-proposal" or payload(peer)["reviewStatus"] != "accepted-draft" or payload(peer)["provenance"].get("reviewGroupIds") != group:
                            fail("Review this interdependent temporal proposal group atomically", "writing_review_group_required")
            elif old and payload(old)["reviewStatus"] != "pending": fail("Resolved proposals cannot silently reopen")
        else:
            identifier(d["chapterId"], "chapterId")
            chapter = merged.get(d["chapterId"])
            if not chapter or chapter["type"] != "chapter" or record_digest(chapter) != d["chapterDigest"]: fail("Writing transaction must pin the exact resulting chapter")
            if d["status"] not in {"ready", "blocked"}: fail("Unknown writing transaction status")
            if not isinstance(d["coverage"], dict) or set(d["coverage"]) != DOMAINS: fail("Declare every coverage domain, including unchanged/unknown")
            for domain, declaration in d["coverage"].items():
                fields(declaration, {"disposition", "reason", "recordIds"})
                if declaration["disposition"] not in {"unchanged", "recorded", "proposed", "unknown"}: fail("Unknown coverage disposition")
                text(declaration["reason"], domain + " reason")
                if not isinstance(declaration["recordIds"], list) or any(i not in merged for i in declaration["recordIds"]): fail("Coverage refers to missing records")
                if declaration["disposition"] in {"recorded", "proposed"} and not declaration["recordIds"]: fail("Changed coverage must name its records")
                if d["status"] == "ready" and declaration["disposition"] in {"unknown", "proposed"}: fail("Unresolved coverage cannot claim readiness")
            pins(d["inputPins"], current, "inputPins")
            if not d["inputPins"]: fail("Retrieve and pin dependencies before writing")
            pins(d["changes"], merged, "changes")
            if any(i not in by_id for i in d["changes"]): fail("Declared changes must be in this atomic package")
            for key in ("checkpointIds", "proposalIds"):
                if not isinstance(d[key], list) or len(d[key]) != len(set(d[key])): fail("Checkpoint/proposal IDs must be unique arrays")
            if not d["checkpointIds"]: fail("Writing transaction requires scene checkpoints")
            for cid in d["checkpointIds"]:
                cp = merged.get(cid)
                if not cp or kind(cp) != "continuity-scene-checkpoint" or data(cp)["editionId"] != d["editionId"] or data(cp)["chapterId"] != d["chapterId"] or cid not in by_id:
                    fail("Commit the chapter's exact scene checkpoints in the same package")
                if d["status"] == "ready" and (data(cp)["status"] != "ready" or scene_issues(cp, merged)): fail("Ready writing requires ready current scene checkpoints")
            required_inputs = {d["editionId"], *chapter["fields"].get("prerequisites", [])}
            for cid in d["checkpointIds"]:
                required_inputs.update(data(merged[cid])["usedIds"])
            required_inputs &= set(current)
            if not required_inputs <= set(d["inputPins"]): fail("Pin the edition, earlier chapter prerequisites and used definitions before writing")
            if d["status"] == "ready":
                for dependency in merged.values():
                    if kind(dependency) == "writing-knowledge-proposal" and payload(dependency)["editionId"] == d["editionId"] and payload(dependency)["branchId"] == d["branchId"]:
                        live = merged[dependency["id"]]
                        relevant = payload(live)["requiredForContinuation"] or any(t["recordId"] in d["inputPins"] for t in payload(live)["targets"])
                        if relevant and payload(live)["reviewStatus"] == "pending": fail("Resolve relied-on pending knowledge before dependent continuation", "writing_pending_dependency")
                    if kind(dependency) == "writing-transaction" and payload(dependency)["editionId"] == d["editionId"] and payload(dependency)["branchId"] == d["branchId"] and payload(dependency)["chapterId"] in d["inputPins"] and payload(dependency)["status"] == "blocked":
                        if payload(dependency)["chapterDigest"] == record_digest(current[payload(dependency)["chapterId"]]): fail("A relied-on chapter has an incomplete writing transaction", "writing_pending_dependency")
                    if kind(dependency) == "writing-transaction" and dependency["id"] != r["id"] and payload(dependency)["editionId"] == d["editionId"] and payload(dependency)["branchId"] == d["branchId"] and payload(dependency)["chapterId"] in d["inputPins"]:
                        if payload(dependency)["chapterDigest"] == record_digest(current[payload(dependency)["chapterId"]]):
                            from .story_writing_delivery import status_from_records
                            for box in payload(dependency)["outbox"]:
                                delivery = status_from_records("validation", merged, dependency["id"], box["idempotencyKey"])
                                if delivery["status"] != "delivered" or not delivery["sourceFresh"]: fail("A relied-on writing delivery is incomplete or stale", "writing_pending_dependency")
            for pid in d["proposalIds"]:
                proposal = merged.get(pid)
                if not proposal or kind(proposal) != "writing-knowledge-proposal" or payload(proposal)["editionId"] != d["editionId"] or payload(proposal)["branchId"] != d["branchId"]: fail("Proposal belongs to a different edition/branch")
                if d["status"] == "ready" and payload(proposal)["reviewStatus"] == "pending": fail("Pending relied-on proposals block continuation")
            fields(d["review"], {"actorLabel", "disposition", "reason"})
            for v in d["review"].values(): text(v, "review field")
            if d["review"]["disposition"] not in {"draft-checked", "needs-review"}: fail("Review cannot claim shared or canon acceptance")
            if d["status"] == "ready" and d["review"]["disposition"] != "draft-checked": fail("Ready transaction requires an attributed draft check")
            if not isinstance(d["outbox"], list) or len(d["outbox"]) > 100: fail("Outbox must be a finite explicit list")
            outbox_ids = set()
            for item in d["outbox"]:
                fields(item, {"owner", "recordIds", "status", "idempotencyKey"})
                text(item["owner"], "delivery owner"); identifier(item["idempotencyKey"], "outbox id")
                if item["status"] != "pending": fail("This local checkpoint queues delivery; it cannot assert external acknowledgement")
                if not isinstance(item["recordIds"], list) or any(i not in merged for i in item["recordIds"]): fail("Outbox target is absent")
                if item["idempotencyKey"] in outbox_ids: fail("Outbox IDs must be unique within a transaction")
                outbox_ids.add(item["idempotencyKey"])
                if item["owner"] == "hapa-second-brain":
                    if not 1 <= len(item["recordIds"]) <= 32 or len(item["recordIds"]) != len(set(item["recordIds"])): fail("Private discovery requires 1..32 unique records")
                    if any(i not in d["changes"] or merged[i]["type"] == "chapter" for i in item["recordIds"]): fail("Private discovery contains only declared non-chapter changes")
    policies = [r for r in current.values() if kind(r) == "writing-policy"]
    for policy in policies:
        d = payload(policy); edition = merged[d["editionId"]]
        chapters = {cid for b in data(edition)["books"] for cid in b["chapterIds"]}
        for r in updates:
            if r["type"] != "chapter" or r["id"] not in chapters or r["id"] in current and record_digest(r) == record_digest(current[r["id"]]): continue
            matches = [t for t in updates if kind(t) == "writing-transaction" and payload(t)["editionId"] == d["editionId"] and payload(t)["branchId"] == d["branchId"] and payload(t)["chapterId"] == r["id"] and payload(t)["chapterDigest"] == record_digest(r)]
            if not matches: fail("Save changed prose and its knowledge checkpoint together; unrecorded facts cannot be relied on", "writing_transaction_required")


class StoryWriting:
    def __init__(self, db):
        self.continuity = StoryContinuity(db)

    def packet(self, project, edition_id, chapter_id, record_ids=None, as_of=None, cut=None, branch_id="draft-main"):
        """Author-only, explicit and complete for the declared dependency closure."""
        identifier(branch_id, "branchId")
        model, events, seq = self.continuity.model(project, as_of)
        records = model["records"]; edition = records.get(edition_id); chapter = records.get(chapter_id)
        if not edition or kind(edition) != "continuity-edition" or not chapter or chapter["type"] != "chapter": fail("Packet needs an existing edition and chapter")
        if chapter_id not in {c for b in data(edition)["books"] for c in b["chapterIds"]}: fail("Chapter is outside the edition")
        requested = list(record_ids or [])
        if len(requested) > 2000 or any(rid not in records for rid in requested): fail("Every requested dependency must exist")
        chosen = {chapter_id, edition_id, *requested}
        scene_rows = [r for r in records.values() if kind(r) == "continuity-scene-checkpoint" and data(r)["editionId"] == edition_id and data(r)["chapterId"] == chapter_id]
        for cp in scene_rows:
            chosen.add(cp["id"]); chosen.update(data(cp)["eventIds"] + data(cp)["usedIds"] + data(cp)["introducedIds"])
        # Explicit project references only; do not indiscriminately load the corpus.
        frontier = list(chosen)
        while frontier:
            rid = frontier.pop(); r = records[rid]; refs = set(r.get("links", []))
            if kind(r) == "continuity-event": refs.update(p["characterId"] for p in data(r)["participants"])
            if kind(r) == "continuity-wiki": refs.update(data(r)["sourceRecordIds"] + data(r)["references"])
            for key in ("sourceIds", "songIds", "characterIds", "conceptIds", "loreIds", "prerequisites"):
                value = r["fields"].get(key, [])
                if isinstance(value, list): refs.update(v for v in value if isinstance(v, str))
            for ref in refs:
                if ref in records and ref not in chosen: chosen.add(ref); frontier.append(ref)
        proposals = [r for r in records.values() if kind(r) == "writing-knowledge-proposal" and payload(r)["editionId"] == edition_id and payload(r)["branchId"] == branch_id and (payload(r)["requiredForContinuation"] or any(t["recordId"] in chosen for t in payload(r)["targets"]))]
        chosen.update(r["id"] for r in proposals)
        states = []
        state_records, disclosure_gaps = reader_records(model, cut)
        for rid in sorted(chosen):
            r = records[rid]
            if kind(r) == "continuity-wiki" and data(r)["wikiType"] == "character" and data(r)["editionId"] == edition_id:
                if rid in state_records and visible(state_records[rid], cut):
                    states.append(replay_state(state_records, edition_id, rid, cut=cut))
        blockers = []
        for proposal in proposals:
            d = payload(proposal)
            if d["reviewStatus"] == "pending": blockers.append({"code":"pending-knowledge-review", "recordId":proposal["id"]})
            for target in d["targets"]:
                if d["reviewStatus"] == "pending" and record_digest(records[target["recordId"]]) != target["expectedDigest"]: blockers.append({"code":"stale-proposal-target", "recordId":proposal["id"]})
            for rid, pin in d["sourcePins"].items():
                if rid not in records or record_digest(records[rid]) != pin: blockers.append({"code":"stale-proposal-source", "recordId":proposal["id"]})
        for state in states: blockers.extend(state["conflicts"])
        transactions = [r for r in records.values() if kind(r) == "writing-transaction" and payload(r)["editionId"] == edition_id and payload(r)["branchId"] == branch_id and payload(r)["chapterId"] in chosen and payload(r)["chapterDigest"] == record_digest(records[payload(r)["chapterId"]])]
        for transaction in transactions:
            if payload(transaction)["status"] != "ready": blockers.append({"code":"incomplete-writing-transaction", "recordId":transaction["id"]})
        for transaction in transactions:
            d = payload(transaction)
            for rid, pin in {**d["inputPins"], **d["changes"]}.items():
                if rid not in records or record_digest(records[rid]) != pin: blockers.append({"code":"stale-writing-basis", "recordId":transaction["id"], "dependencyId":rid})
        chosen.update(r["id"] for r in transactions)
        from .story_writing_delivery import status_from_records
        deliveries = []
        for tx in transactions:
            for outbox in payload(tx)["outbox"]:
                delivery = status_from_records(project, records, tx["id"], outbox["idempotencyKey"])
                deliveries.append(delivery)
                if delivery["receipt"]: chosen.add(delivery["receipt"]["id"])
                if delivery["status"] != "delivered" or not delivery["sourceFresh"]:
                    blockers.append({"code":"writing-delivery-incomplete", "recordId":tx["id"], "outboxId":outbox["idempotencyKey"], "status":delivery["status"], "sourceFresh":delivery["sourceFresh"]})
        for cp in scene_rows: blockers.extend(scene_issues(cp, records))
        result = {"schemaVersion":SCHEMA, "projectId":project, "editionId":edition_id, "branchId":branch_id, "chapterId":chapter_id,
                  "perspective":"author-only-not-a-character-packet", "asOfSequence":seq,
                  "tail": {"sequence":seq,"digest":events[-1]["eventDigest"]} if events else None,
                  "records":[copy.deepcopy(records[rid]) for rid in sorted(chosen)], "states":states,
                  "disclosureGaps":disclosure_gaps, "recordDisclosure":"author records remain unrestricted; reader cut applies to state only",
                  "recordPins":{rid:record_digest(records[rid]) for rid in sorted(chosen)},
                  "notes":[n for n in model["notes"] if n["recordId"] in chosen or n["recordId"] is None],
                  "answers":{rid:answers for rid,answers in model["answers"].items() if rid in chosen},
                  "deliveries":deliveries,
                  "continuation":{"allowed":not blockers,"blockers":blockers,"coverage":"declared dependency closure; no automatic semantic completeness claim", "legacyUnattested":not bool(transactions)},
                  "coverage":{"includedRecords":len(chosen),"projectRecords":len(records),"omittedRecordIds":sorted(set(records)-chosen),"truncated":False},
                  "authority":AUTHORITY, "receipt":"prepared-not-delivered-or-read"}
        result["packetDigest"] = digest(result)
        return result
