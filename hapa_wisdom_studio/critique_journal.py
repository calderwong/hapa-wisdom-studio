"""Studio-owned, local critique custody. No provider execution or accepted-head writes.

The existing Experience ledger deliberately excludes prose; this journal keeps
inspectable findings and rationale alongside exact source-owned Card snapshots.
Every durable row is immutable. Views are pure folds of the hash-linked journal.
"""
from __future__ import annotations

import copy
import difflib
import hashlib
import math
import re
from datetime import datetime
from typing import Any

from .db import Database, json_dump, json_load, utc_now

COMMAND = "hapa.critique-journal-command.v1"
EVENT = "hapa.critique-journal-event.v1"
PROJECTION = "hapa.critique-journal-projection.v1"
HUMAN = "human:authenticated-operator"
KINDS = {"catalog-pinned", "manuscript-pinned", "assessment-imported", "assessment-corrected", "response-added",
         "decision-recorded", "action-proposed", "revision-linked", "reassessment-imported", "reading-target-selected", "source-document-pinned"}
ARTIFACTS = {"Diagnosis", "priority score", "one recommended action", "preserve note", "success test"}
AUTHORITY = {"owner": "hapa-wisdom-studio", "custody": "local-append-only-sqlite",
             "cardBoundary": "immutable-pin-of-source-owned-card-revision",
             "legacyCardCustody": True, "overwindAcknowledged": False,
             "acceptedHeadMutationPerformed": False, "canonMutationPerformed": False,
             "providerInvocationPerformed": False, "avatarParticipation": "not-invoked"}
IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,239}$")


class CritiqueJournalError(ValueError):
    def __init__(self, message: str, code: str = "critique_contract_invalid", status: int = 400):
        self.code, self.status = code, status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def text_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def exact(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise CritiqueJournalError(f"{label} must match its closed schema: {sorted(fields)}")
    return value


def text(value: Any, label: str, maximum: int = 20000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise CritiqueJournalError(f"{label} requires bounded nonempty text")
    return value


def identifier(value: Any, label: str) -> str:
    if not IDENTIFIER.fullmatch(text(value, label, 240)):
        raise CritiqueJournalError(f"{label} requires an opaque identifier")
    return value


def sha(value: Any, label: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", text(value, label, 64)):
        raise CritiqueJournalError(f"{label} requires SHA-256")
    return value


def public_material(value: Any) -> None:
    """Explicit rationale is welcome; hidden reasoning/scratchpads are not custody."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key.lower().replace("-", "_") in {
                "chain_of_thought", "hidden_reasoning", "private_reasoning", "scratchpad",
                "raw_scratchpad", "assistant_scratchpad", "private_thoughts",
            }:
                raise CritiqueJournalError("Store public findings and rationale, not hidden reasoning")
            public_material(item)
    elif isinstance(value, list):
        for item in value:
            public_material(item)
    elif isinstance(value, float) and not math.isfinite(value):
        raise CritiqueJournalError("Nonfinite numbers are forbidden")


def command(kind: str, key: str, data: dict[str, Any]) -> dict[str, Any]:
    return {"schemaVersion": COMMAND, "kind": kind, "idempotencyKey": key, "data": data}


class CritiqueJournal:
    def __init__(self, db: Database):
        self.db = db
        db.connection.executescript("""
        CREATE TABLE IF NOT EXISTS critique_journal_events (
          id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id),
          sequence INTEGER NOT NULL CHECK(sequence>0), idempotency_key TEXT NOT NULL,
          request_digest TEXT NOT NULL CHECK(length(request_digest)=64),
          previous_digest TEXT, event_digest TEXT NOT NULL CHECK(length(event_digest)=64),
          payload_json TEXT NOT NULL, created_at TEXT NOT NULL,
          UNIQUE(project_id, sequence), UNIQUE(project_id, idempotency_key));
        CREATE TRIGGER IF NOT EXISTS critique_journal_no_update
        BEFORE UPDATE ON critique_journal_events BEGIN
          SELECT RAISE(ABORT, 'Critique journal is append-only'); END;
        CREATE TRIGGER IF NOT EXISTS critique_journal_no_delete
        BEFORE DELETE ON critique_journal_events BEGIN
          SELECT RAISE(ABORT, 'Critique journal is append-only'); END;
        """)

    def _project(self, project_id: str) -> None:
        identifier(project_id, "projectId")
        if not self.db.one("SELECT id FROM projects WHERE id=?", (project_id,)):
            raise CritiqueJournalError("Unknown critique project", "critique_scope_unknown", 404)

    def events(self, project_id: str) -> list[dict[str, Any]]:
        self._project(project_id)
        return [json_load(row["payload_json"], {}) for row in self.db.all(
            "SELECT payload_json FROM critique_journal_events WHERE project_id=? ORDER BY sequence", (project_id,))]

    def get(self, project_id: str, event_id: str) -> dict[str, Any]:
        self._project(project_id)
        row = self.db.one("SELECT payload_json FROM critique_journal_events WHERE id=? AND project_id=?",
                          (event_id, project_id))
        if not row:
            raise CritiqueJournalError("Event is outside this project", "critique_scope_unknown", 404)
        return json_load(row["payload_json"], {})

    def _reference(self, project_id: str, event_id: Any, kinds: set[str]) -> dict[str, Any]:
        event = self.get(project_id, identifier(event_id, "event reference"))
        if event["kind"] not in kinds:
            raise CritiqueJournalError("Event reference has the wrong kind", "critique_link_invalid", 409)
        return event

    def _card(self, project_id: str, card_id: str) -> dict[str, Any]:
        cards = [e for e in self.events(project_id) if e["kind"] == "catalog-pinned"]
        if not cards:
            raise CritiqueJournalError("Pin source Cards before importing findings", "critique_link_invalid", 409)
        card = next((c for c in cards[-1]["data"]["cards"] if c["cardId"] == card_id), None)
        if not card:
            raise CritiqueJournalError("Card not present in pinned catalog", "critique_link_invalid", 409)
        return card

    def _validate(self, project_id: str, kind: str, data: dict[str, Any], actor: str) -> None:
        public_material(data)
        if kind == "catalog-pinned":
            exact(data, {"cards", "catalogDigest", "sourceLabel"}, kind)
            text(data["sourceLabel"], "sourceLabel", 500)
            if not isinstance(data["cards"], list) or not 1 <= len(data["cards"]) <= 500:
                raise CritiqueJournalError("Pin a bounded catalog")
            if digest(data["cards"]) != data["catalogDigest"]:
                raise CritiqueJournalError("Catalog snapshot digest mismatch")
            ids = [c["cardId"] for c in data["cards"]]
            if len(ids) != len(set(ids)):
                raise CritiqueJournalError("Duplicate source Cards")
            for card in data["cards"]:
                row = self.db.one("SELECT card_id,payload_json FROM card_revisions WHERE id=?",
                                  (card["revision"]["revisionId"],))
                if not row or row["card_id"] != card["cardId"] or json_load(row["payload_json"], {}) != card:
                    raise CritiqueJournalError("Card pin must equal its exact source-owned revision", "critique_source_mismatch", 409)
        elif kind == "manuscript-pinned":
            exact(data, {"revisionLabel", "sourceLabel", "content", "sha256"}, kind)
            text(data["revisionLabel"], "revisionLabel", 240)
            text(data["sourceLabel"], "sourceLabel", 500)
            text(data["content"], "manuscript content", 16 * 1024 * 1024)
            if text_digest(data["content"]) != data["sha256"]:
                raise CritiqueJournalError("Manuscript snapshot digest mismatch")
        elif kind == "source-document-pinned":
            exact(data, {"manuscriptEventId", "manuscriptSha256", "documentRole", "sourceLabel", "content", "sha256"}, kind)
            manuscript = self._reference(project_id, data["manuscriptEventId"], {"manuscript-pinned"})
            if manuscript["data"]["sha256"] != data["manuscriptSha256"]:
                raise CritiqueJournalError("Supporting document manuscript binding mismatch")
            if data["documentRole"] not in {"source-notes-and-author-readthrough", "critique-packet", "critique-report", "editorial-response-bundle"}:
                raise CritiqueJournalError("Unknown supporting document role")
            text(data["sourceLabel"], "sourceLabel", 500)
            text(data["content"], "supporting document content", 16 * 1024 * 1024)
            if text_digest(data["content"]) != data["sha256"]:
                raise CritiqueJournalError("Supporting document digest mismatch")
            if data['documentRole']=='editorial-response-bundle':
                bundle=json_load(data['content'],{});docs=bundle.get('documents',[])
                if bundle.get('schemaVersion')!='hapa.editorial-response-bundle.v1' or bundle.get('authorship')!='machine-authored' or bundle.get('manuscriptSha256')!=data['manuscriptSha256'] or not isinstance(docs,list):
                    raise CritiqueJournalError('Invalid public machine response bundle')
                paths=[]
                for doc in docs:
                    exact(doc,{'path','content','sha256'},'response source document');text(doc['path'],'document.path',500)
                    if not isinstance(doc['content'],str) or text_digest(doc['content'])!=doc['sha256']:raise CritiqueJournalError('Response source document digest mismatch')
                    if doc['path'].endswith('.json'):public_material(json_load(doc['content'],{}))
                    paths.append(doc['path'])
                if len(paths)!=len(set(paths)) or not {'SUMMARY.md','PRIORITIZED_PROPOSAL.md','RESPONSES.json','PROPOSALS.json'}<=set(paths):raise CritiqueJournalError('Machine response bundle documents incomplete or duplicated')
                by_path={d['path']:d for d in docs}
                for path,key in [('RESPONSES.json','responses'),('PROPOSALS.json','proposals')]:
                    if not isinstance(json_load(by_path[path]['content'],{}).get(key),list):raise CritiqueJournalError('Invalid machine response/proposal source records')
        elif kind == "reading-target-selected":
            exact(data, {"manuscriptEventId", "manuscriptSha256", "narrativeWordCount", "wordCountMethod",
                         "stage", "summary", "rationale", "supersedesEventId"}, kind)
            manuscript = self._reference(project_id, data["manuscriptEventId"], {"manuscript-pinned"})
            if manuscript["data"]["sha256"] != data["manuscriptSha256"]:
                raise CritiqueJournalError("Reading target manuscript binding mismatch")
            if isinstance(data["narrativeWordCount"], bool) or not isinstance(data["narrativeWordCount"], int) or data["narrativeWordCount"] < 1:
                raise CritiqueJournalError("Reading target requires a positive attributed narrative word count")
            for field in ["wordCountMethod", "stage", "summary", "rationale"]:
                text(data[field], field)
            if data["supersedesEventId"]:
                self._reference(project_id, data["supersedesEventId"], {kind})
        elif kind in {"assessment-imported", "assessment-corrected", "reassessment-imported"}:
            exact(data, {"cardId", "cardRevisionId", "cardSourceDigest", "cardSnapshotDigest", "catalogEventId",
                         "outputContractDigest", "manuscriptEventId", "manuscriptSha256", "assessmentId",
                         "runId", "reportedActor", "source", "outputs", "vector", "publicRecord",
                         "supersedesEventId", "responseEventIds", "revisionEventId"}, kind)
            catalog = self._reference(project_id, data["catalogEventId"], {"catalog-pinned"})
            card = next((c for c in catalog["data"]["cards"] if c["cardId"] == data["cardId"]), None)
            if card is None:
                raise CritiqueJournalError("Finding Card missing from its pinned catalog")
            expected = (card["revision"]["revisionId"], card["provenance"]["sourceDigest"],
                        digest(card), card["outputContract"]["contractDigest"])
            actual = tuple(data[k] for k in ["cardRevisionId", "cardSourceDigest", "cardSnapshotDigest", "outputContractDigest"])
            if expected != actual:
                raise CritiqueJournalError("Finding source Card/contract binding mismatch", "critique_source_mismatch", 409)
            manuscript = self._reference(project_id, data["manuscriptEventId"], {"manuscript-pinned"})
            if manuscript["data"]["sha256"] != data["manuscriptSha256"]:
                raise CritiqueJournalError("Finding manuscript binding mismatch")
            identifier(data["assessmentId"], "assessmentId")
            identifier(data["runId"], "runId")
            exact(data["reportedActor"], {"label", "type", "verification"}, "reportedActor")
            text(data["reportedActor"]["label"], "reportedActor.label", 500)
            if data["reportedActor"]["type"] != "external-assessment" or data["reportedActor"]["verification"] != "reported-not-runtime-verified":
                raise CritiqueJournalError("Imported critique actors must be labeled as reported external assessments")
            source = exact(data["source"], {"name", "sha256", "recordDigest", "wrapper"}, "source")
            text(source["name"], "source.name", 500)
            sha(source["sha256"], "source.sha256")
            if digest(data["publicRecord"]) != source["recordDigest"]:
                raise CritiqueJournalError("Original assessment record digest mismatch")
            wrapper=source['wrapper']
            if isinstance(wrapper,dict) and wrapper.get('packetEventId'):
                packet=self._reference(project_id,wrapper['packetEventId'],{'source-document-pinned'})
                pd=packet['data']
                if pd['documentRole']!='critique-packet' or pd['manuscriptEventId']!=data['manuscriptEventId'] or pd['sha256']!=source['sha256']:
                    raise CritiqueJournalError('Critique packet does not match the assessment source/manuscript')
                original=json_load(pd['content'],{});records=original.get('records',original.get('cards',original.get('assessments',[]))) if isinstance(original,dict) else []
                if sum(digest(record)==source['recordDigest'] for record in records)!=1:
                    raise CritiqueJournalError('Assessment record is not uniquely present in its exact source packet')
            if isinstance(wrapper,dict):
                if wrapper.get('reportEventId'):
                    report=self._reference(project_id,wrapper['reportEventId'],{'source-document-pinned'})['data']
                    if report['documentRole']!='critique-report' or report['manuscriptEventId']!=data['manuscriptEventId'] or report['sha256']!=wrapper.get('reportSha256'):
                        raise CritiqueJournalError('Critique report does not match its manuscript/source receipt')
                for prior_id in wrapper.get('priorReviewEventIds',[]):
                    prior=self._reference(project_id,prior_id,{'assessment-imported','assessment-corrected','reassessment-imported'})
                    if prior['data']['cardId']!=data['cardId'] or prior['data']['manuscriptEventId']==data['manuscriptEventId']:
                        raise CritiqueJournalError('Prior-review reference must retain its Card and a distinct manuscript')
            outputs = exact(data["outputs"], ARTIFACTS, "outputs")
            for artifact in ARTIFACTS - {"priority score"}:
                if not outputs[artifact] or not isinstance(outputs[artifact], (dict, str)):
                    raise CritiqueJournalError(f"{artifact} must retain its public structured finding")
            priority = outputs["priority score"]
            if isinstance(priority, bool) or not isinstance(priority, (int, float)) or not 0 <= priority <= 100:
                raise CritiqueJournalError("Priority score must be numeric 0–100")
            if not outputs["success test"] or not isinstance(outputs["success test"], (dict, str)):
                raise CritiqueJournalError("Success test must retain a prospective test")
            if not isinstance(data["vector"], dict) or not data["vector"]:
                raise CritiqueJournalError("A full critique vector is required")
            vector = data["vector"]
            for key, maximum in [("applicability_score", 2), ("impact_score", 5), ("confidence", 1)]:
                value = vector.get(key)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= maximum:
                    raise CritiqueJournalError(f"vector.{key} must be numeric 0–{maximum}")
            if vector.get("quality_score") not in {0, 2, 4, None, "not-applicable"} or isinstance(vector.get("quality_score"), bool):
                raise CritiqueJournalError("Quality uses literal 0/2/4 anchors or explicit nonapplicable abstention")
            if vector.get("quality_score") in {None, "not-applicable"} and vector["applicability_score"] != 0:
                raise CritiqueJournalError("Applicable findings must have a literal quality score")
            if vector.get("priority_score") != priority:
                raise CritiqueJournalError("Vector and required-artifact priority disagree")
            public_contract = data["publicRecord"].get("source_output_contract", data["publicRecord"].get("exact_card_contract", data["publicRecord"].get("unmodified_output_contract", data["publicRecord"].get("output_contract"))))
            if public_contract is not None and public_contract != card["outputContract"]:
                raise CritiqueJournalError("Imported source contract does not equal the exact pinned contract")
            if kind == "assessment-imported" and any(data[k] for k in ["supersedesEventId", "responseEventIds", "revisionEventId"]):
                raise CritiqueJournalError("An initial finding has no fabricated response/revision links")
            if kind in {"assessment-corrected", "reassessment-imported"}:
                baseline = self._reference(project_id, data["supersedesEventId"], {"assessment-imported", "assessment-corrected", "reassessment-imported"})
                if baseline["data"]["cardId"] != data["cardId"]:
                    raise CritiqueJournalError("Reassessment must retain the same source Card")
                if kind == "assessment-corrected":
                    if data["revisionEventId"] is not None or data["manuscriptEventId"] != baseline["data"]["manuscriptEventId"]:
                        raise CritiqueJournalError("Assessment correction retains the original manuscript")
                    self._responses(project_id, data["responseEventIds"], baseline["eventId"])
                    return
                revision = self._reference(project_id, data["revisionEventId"], {"revision-linked"})
                if revision["data"]["manuscriptEventId"] != data["manuscriptEventId"]:
                    raise CritiqueJournalError("Reassessment must bind its revised manuscript")
                if baseline["eventId"] not in revision["data"]["findingEventIds"]:
                    raise CritiqueJournalError("Revision must reference the original finding")
                self._responses(project_id, data["responseEventIds"], baseline["eventId"])
        elif kind in {"response-added", "decision-recorded", "action-proposed"}:
            fields = {"findingEventId", "summary", "rationale", "supersedesEventId"}
            if kind == "decision-recorded":
                fields |= {"decision", "responseEventId"}
            exact(data, fields, kind)
            finding = self._reference(project_id, data["findingEventId"], {"assessment-imported", "assessment-corrected", "reassessment-imported"})
            text(data["summary"], "summary")
            text(data["rationale"], "rationale")
            receipt=json_load(data['rationale'],{})
            if isinstance(receipt,dict) and receipt.get('schemaVersion')=='hapa.editorial-author-response-receipt.v1':
                if kind!='response-added' or actor==HUMAN or receipt.get('authorship')!='machine-authored':
                    raise CritiqueJournalError('Typed machine responses cannot be human decisions or attributed to the human operator')
                bundle=self._reference(project_id,receipt.get('sourceBundleEventId'),{'source-document-pinned'})['data']
                if bundle['documentRole']!='editorial-response-bundle' or bundle['sha256']!=receipt.get('sourceBundleSha256') or bundle['manuscriptEventId']!=finding['data']['manuscriptEventId'] or bundle['manuscriptSha256']!=finding['data']['manuscriptSha256']:
                    raise CritiqueJournalError('Machine response bundle binding mismatch')
                payload=json_load(bundle['content'],{})
                if payload.get('schemaVersion')!='hapa.editorial-response-bundle.v1' or payload.get('manuscriptSha256')!=finding['data']['manuscriptSha256']:raise CritiqueJournalError('Machine response bundle schema/manuscript mismatch')
                document=next((d for d in payload.get('documents',[]) if d.get('path')==receipt.get('sourceDocumentPath')),None)
                if not document or text_digest(document['content'])!=document['sha256'] or document['sha256']!=receipt.get('sourceDocumentSha256'):
                    raise CritiqueJournalError('Machine response source document digest mismatch')
                records=json_load(document['content'],{}).get('responses',[]);index=receipt.get('sourceRecordIndex')
                if type(index)!=int or not 0<=index<len(records):raise CritiqueJournalError('Machine response record outside its source')
                record=records[index]
                if digest(record)!=receipt.get('sourceRecordDigest') or record.get('actual_finding_event_id')!=finding['eventId'] or record.get('card_id')!=finding['data']['cardId'] or record.get('manuscript_sha256')!=finding['data']['manuscriptSha256'] or record.get('author_response')!=receipt.get('publicResponse'):
                    raise CritiqueJournalError('Machine response record/finding binding mismatch')
                binding=record.get('card_binding',{});source=record.get('source',{})
                if binding.get('card_revision_id')!=finding['data']['cardRevisionId'] or binding.get('output_contract_digest')!=finding['data']['outputContractDigest'] or binding.get('source_digest_as_recorded')!=finding['data']['cardSourceDigest'] or source.get('packet_sha256')!=finding['data']['source']['sha256'] or source.get('record_canonical_sha256')!=finding['data']['source']['recordDigest']:
                    raise CritiqueJournalError('Machine response Card/assessment source mismatch')
                response=record['author_response']
                if receipt.get('basisManuscriptEventId')!=finding['data']['manuscriptEventId'] or receipt.get('basisManuscriptSha256')!=finding['data']['manuscriptSha256'] or receipt.get('disposition')!=response.get('disposition') or receipt.get('rationale')!=response.get('rationale') or response.get('authorship')!='machine-authored' or response.get('revision_executed') is not False or response.get('human_decision') is not False or response.get('formal_gain_accepted') is not False or response.get('candidate_sha256') is not None:
                    raise CritiqueJournalError('Machine response must retain its unexecuted, unaccepted public rationale')
            if data["supersedesEventId"]:
                previous = self._reference(project_id, data["supersedesEventId"], {kind})
                if previous["data"]["findingEventId"] != finding["eventId"]:
                    raise CritiqueJournalError("Correction must retain its finding link")
            if kind == "decision-recorded":
                if actor != HUMAN:
                    raise CritiqueJournalError("Human decisions require the authenticated browser operator", "critique_human_required", 403)
                if data["decision"] not in {"accept", "reject", "defer"}:
                    raise CritiqueJournalError("Human decision must be accept/reject/defer")
                self._responses(project_id, [data["responseEventId"]], finding["eventId"])
        elif kind == "revision-linked":
            exact(data, {"manuscriptEventId", "baselineManuscriptEventId", "findingEventIds", "responseEventIds",
                         "summary", "rationale", "passages"}, kind)
            current = self._reference(project_id, data["manuscriptEventId"], {"manuscript-pinned"})
            baseline = self._reference(project_id, data["baselineManuscriptEventId"], {"manuscript-pinned"})
            if current["eventId"] == baseline["eventId"]:
                raise CritiqueJournalError("A revision must reference a separate manuscript snapshot")
            text(data["summary"], "summary")
            text(data["rationale"], "rationale")
            if not isinstance(data["findingEventIds"], list) or not data["findingEventIds"]:
                raise CritiqueJournalError("Revision must reference its findings")
            for event_id in data["findingEventIds"]:
                finding = self._reference(project_id, event_id, {"assessment-imported", "assessment-corrected", "reassessment-imported"})
                if finding["data"]["manuscriptEventId"] != baseline["eventId"]:
                    raise CritiqueJournalError("Revision baseline must match its findings")
            if not isinstance(data["responseEventIds"], list) or not data["responseEventIds"]:
                raise CritiqueJournalError("Link actual responses before recording revision lineage")
            for event_id in data["responseEventIds"]:
                response = self._reference(project_id, event_id, {"response-added", "action-proposed"})
                if response["data"]["findingEventId"] not in data["findingEventIds"]:
                    raise CritiqueJournalError("Revision response must address a linked finding")
            if not isinstance(data["passages"], list) or not data["passages"]:
                raise CritiqueJournalError("Revision must link at least one exact passage pair")
            for passage in data["passages"]:
                exact(passage, {"label", "beforeStart", "beforeEnd", "afterStart", "afterEnd"}, "passage")
                text(passage["label"], "passage.label", 500)
                for prefix, manuscript in [("before", baseline), ("after", current)]:
                    start, end = passage[prefix + "Start"], passage[prefix + "End"]
                    if isinstance(start, bool) or isinstance(end, bool) or not isinstance(start, int) or not isinstance(end, int) or not 0 <= start <= end <= len(manuscript["data"]["content"]):
                        raise CritiqueJournalError("Passage offsets must bind exact Unicode code points")
        else:
            raise CritiqueJournalError("Unknown critique event kind")

    def _responses(self, project_id: str, ids: Any, finding: str) -> None:
        if not isinstance(ids, list) or len(ids) != len(set(ids)):
            raise CritiqueJournalError("Response links must be a unique list")
        for event_id in ids:
            response = self._reference(project_id, event_id, {"response-added", "action-proposed"})
            if response["data"]["findingEventId"] != finding:
                raise CritiqueJournalError("Response must address this exact finding")

    def _append(self, project_id: str, request: dict[str, Any], actor: str, cx: Any) -> tuple[dict[str, Any], bool]:
        exact(request, {"schemaVersion", "kind", "idempotencyKey", "data"}, "command")
        if request["schemaVersion"] != COMMAND or request["kind"] not in KINDS:
            raise CritiqueJournalError("Unsupported critique contract")
        identifier(request["idempotencyKey"], "idempotencyKey")
        identifier(actor, "actorId")
        identity = digest({"request": request, "actorId": actor})
        existing = cx.execute("SELECT request_digest,payload_json FROM critique_journal_events WHERE project_id=? AND idempotency_key=?",
                              (project_id, request["idempotencyKey"])).fetchone()
        if existing:
            if existing["request_digest"] != identity:
                raise CritiqueJournalError("Idempotency key already binds different content/actor", "critique_idempotency_conflict", 409)
            return json_load(existing["payload_json"], {}), False
        self._validate(project_id, request["kind"], request["data"], actor)
        if request["kind"] == "reading-target-selected":
            previous = next((e for e in reversed(self.events(project_id)) if e["kind"] == request["kind"]), None)
            if request["data"]["supersedesEventId"] != (previous["eventId"] if previous else None):
                raise CritiqueJournalError("Reading target must reference the previous target selection")
        tail = cx.execute("SELECT sequence,event_digest FROM critique_journal_events WHERE project_id=? ORDER BY sequence DESC LIMIT 1", (project_id,)).fetchone()
        event_id = "critique-" + digest({"project": project_id, "key": request["idempotencyKey"]})[:32]
        event = {"schemaVersion": EVENT, "eventId": event_id, "projectId": project_id,
                 "sequence": tail["sequence"] + 1 if tail else 1,
                 "previousDigest": tail["event_digest"] if tail else None,
                 "idempotencyKey": request["idempotencyKey"], "requestDigest": identity,
                 "kind": request["kind"], "actorId": actor, "recordedAt": utc_now(),
                 "data": copy.deepcopy(request["data"]), "authority": copy.deepcopy(AUTHORITY)}
        event["eventDigest"] = digest(event)
        cx.execute("INSERT INTO critique_journal_events VALUES (?,?,?,?,?,?,?,?,?)",
                   (event_id, project_id, event["sequence"], request["idempotencyKey"], identity,
                    event["previousDigest"], event["eventDigest"], json_dump(event), event["recordedAt"]))
        self.db.append_event("critique." + request["kind"], "critique-journal", project_id,
                             {"eventId": event_id, "eventDigest": event["eventDigest"], "sequence": event["sequence"]},
                             actor_id=actor, causation_id=request["data"].get("findingEventId"),
                             correlation_id=request["data"].get("runId"), connection=cx)
        return event, True

    def append_batch(self, project_id: str, requests: list[dict[str, Any]], actor: str = "requester:local-cli") -> dict[str, Any]:
        self._project(project_id)
        if not isinstance(requests, list) or not 1 <= len(requests) <= 1000:
            raise CritiqueJournalError("Submit 1–1000 critique commands")
        events, appended = [], 0
        with self.db.transaction() as cx:
            for request in requests:
                event, created = self._append(project_id, request, actor, cx)
                events.append(event)
                appended += int(created)
        return {"ok": True, "appended": appended, "deduplicated": len(events) - appended,
                "eventIds": [e["eventId"] for e in events], "authority": AUTHORITY}

    def replay(self, project_id: str) -> dict[str, Any]:
        rows = self.db.all("SELECT * FROM critique_journal_events WHERE project_id=? ORDER BY sequence", (project_id,))
        self._project(project_id)
        previous, failures = None, []
        for index, row in enumerate(rows, 1):
            valid = False
            try:
                event = json_load(row["payload_json"], {})
                document = {k: v for k, v in event.items() if k != "eventDigest"}
                request = command(event["kind"], event["idempotencyKey"], event["data"])
                valid = (event["schemaVersion"] == EVENT and event["authority"] == AUTHORITY
                     and event["projectId"] == row["project_id"] == project_id
                     and event["sequence"] == row["sequence"] == index
                     and event["previousDigest"] == row["previous_digest"] == previous
                     and event["eventDigest"] == row["event_digest"] == digest(document)
                     and event["requestDigest"] == row["request_digest"] == digest({"request": request, "actorId": event["actorId"]})
                     and event["eventId"] == row["id"] == "critique-" + digest({"project": project_id, "key": event["idempotencyKey"]})[:32]
                         and event["recordedAt"] == row["created_at"] and event["idempotencyKey"] == row["idempotency_key"])
                self._validate(project_id, event["kind"], event["data"], event["actorId"])
                # Links must point backwards, so replay cannot accept cycles/future links.
                references = self._links(event)
                if any(self.get(project_id, ref)["sequence"] >= index for ref in references):
                    valid = False
                mirror = self.db.all("SELECT payload_json FROM events WHERE aggregate_type='critique-journal' AND aggregate_id=? AND event_type=?",
                                 (project_id, "critique." + event["kind"]))
                matches = [json_load(r["payload_json"], {}) for r in mirror if json_load(r["payload_json"], {}).get("eventId") == event["eventId"]]
                if matches != [{"eventId": event["eventId"], "eventDigest": event["eventDigest"], "sequence": index}]:
                    valid = False
            except (ValueError, KeyError, TypeError, AttributeError):
                valid = False
            if not valid:
                failures.append(row["id"])
            previous = row["event_digest"]
        return {"ok": not failures, "schemaVersion": "hapa.critique-journal-replay.v1", "projectId": project_id,
                "eventCount": len(rows), "tailDigest": previous, "failures": failures, "projectionRebuiltFromEvents": True}

    @staticmethod
    def _links(event: dict[str, Any]) -> list[str]:
        d = event["data"]
        values = [d.get(k) for k in ["findingEventId", "catalogEventId", "manuscriptEventId", "baselineManuscriptEventId",
                                     "supersedesEventId", "revisionEventId", "responseEventId"]]
        wrapper=d.get('source',{}).get('wrapper',{})
        references=([wrapper[k] for k in ['packetEventId','reportEventId'] if wrapper.get(k)]+wrapper.get('priorReviewEventIds',[])) if isinstance(wrapper,dict) else []
        receipt=json_load(d.get('rationale',''),{})
        if isinstance(receipt,dict) and receipt.get('schemaVersion')=='hapa.editorial-author-response-receipt.v1':references += [receipt['sourceBundleEventId']]
        return [v for v in values if v] + d.get("findingEventIds", []) + d.get("responseEventIds", [])+references

    def projection(self, project_id: str) -> dict[str, Any]:
        events = self.events(project_id)
        catalog = next((e for e in reversed(events) if e["kind"] == "catalog-pinned"), None)
        roster = catalog["data"]["cards"] if catalog else []
        items = []
        for card in roster:
            findings = [e for e in events if e["kind"] in {"assessment-imported", "assessment-corrected", "reassessment-imported"} and e["data"]["cardId"] == card["cardId"]]
            latest = findings[-1] if findings else None
            related = [e for e in events if e["data"].get("findingEventId") == (latest or {}).get("eventId") and latest]
            responses = [e for e in related if e["kind"] == "response-added"]
            decisions = [e for e in related if e["kind"] == "decision-recorded"]
            items.append({"cardId": card["cardId"], "name": card["name"], "deck": card["deck"],
                          "cardRevisionId": card["revision"]["revisionId"], "findingCount": len(findings),
                          "findingEventId": latest["eventId"] if latest else None,
                          "priority": latest["data"]["outputs"]["priority score"] if latest else None,
                          "diagnosis": latest["data"]["outputs"]["Diagnosis"] if latest else None,
                          "status": decisions[-1]["data"]["decision"] if decisions else "responded" if responses else "awaiting-response" if latest else "awaiting-assessment",
                          "responseCount": len(responses), "decisionCount": len(decisions)})
        findings = [e for e in events if e["kind"] in {"assessment-imported", "assessment-corrected", "reassessment-imported"}]
        outstanding = []
        for f in findings:
            responses = [e for e in events if e["kind"] == "response-added" and e["data"]["findingEventId"] == f["eventId"]]
            decisions = [e for e in events if e["kind"] == "decision-recorded" and e["data"]["findingEventId"] == f["eventId"]]
            if not responses or not decisions:
                outstanding.append({"findingEventId": f["eventId"], "cardId": f["data"]["cardId"],
                                    "missingResponse": not responses, "missingHumanDecision": not decisions})
        return {"schemaVersion": PROJECTION, "projectId": project_id, "authority": AUTHORITY,
                "summary": {"pinnedCards": len(items), "assessedCards": sum(bool(i["findingCount"]) for i in items),
                            "missingAssessments": sum(not i["findingCount"] for i in items),
                            "findingRecords": len(findings), "responses": sum(e["kind"] == "response-added" for e in events),
                            "humanDecisions": sum(e["kind"] == "decision-recorded" for e in events),
                            "reassessments": sum(e["kind"] == "reassessment-imported" for e in events),
                            "outstandingFindings": len(outstanding)},
                "items": items, "outstanding": outstanding,
                "readingTarget": next(({"eventId":e["eventId"],"actorId":e["actorId"],"recordedAt":e["recordedAt"],**e["data"]}
                                        for e in reversed(events) if e["kind"] == "reading-target-selected"), None),
                "manuscripts": [{"eventId": e["eventId"], "revisionLabel": e["data"]["revisionLabel"], "sha256": e["data"]["sha256"]} for e in events if e["kind"] == "manuscript-pinned"],
                "tail": {"sequence": events[-1]["sequence"], "digest": events[-1]["eventDigest"]} if events else None}

    def card_detail(self, project_id: str, card_id: str) -> dict[str, Any]:
        card = self._card(project_id, card_id)
        events = self.events(project_id)
        findings = [e for e in events if e["kind"] in {"assessment-imported", "assessment-corrected", "reassessment-imported"} and e["data"]["cardId"] == card_id]
        ids = {e["eventId"] for e in findings}
        catalog_ids = {e["data"]["catalogEventId"] for e in findings}
        card_snapshots = [{"catalogEventId": e["eventId"], "cardSnapshot": c, "cardSnapshotDigest": digest(c)}
                          for e in events if e["kind"] == "catalog-pinned" and e["eventId"] in catalog_ids
                          for c in e["data"]["cards"] if c["cardId"] == card_id]
        history = [e for e in events if e["eventId"] in ids or e["data"].get("findingEventId") in ids or ids.intersection(e["data"].get("findingEventIds", []))]
        snapshots = {e["eventId"]: e for e in events if e["kind"] == "manuscript-pinned" and any(e["eventId"] in self._links(h) for h in history)}
        diffs = []
        for e in history:
            if e["kind"] == "revision-linked":
                d = e["data"]
                before = snapshots[d["baselineManuscriptEventId"]]["data"]["content"]
                after = snapshots[d["manuscriptEventId"]]["data"]["content"]
                diffs.append({"eventId": e["eventId"], "diff": "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), fromfile="baseline", tofile="revision")),
                              "passages": [{**p, "before": before[p["beforeStart"]:p["beforeEnd"]], "after": after[p["afterStart"]:p["afterEnd"]]} for p in d["passages"]]})
        return {"projectId": project_id, "cardId": card_id, "cardSnapshot": card, "cardSnapshotDigest": digest(card),
                "cardSnapshots": card_snapshots, "history": history, "manuscripts": list(snapshots.values()), "diffs": diffs, "authority": AUTHORITY}
