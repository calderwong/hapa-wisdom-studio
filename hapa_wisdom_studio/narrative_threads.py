from __future__ import annotations

import copy
import sqlite3
from typing import Any, Mapping, Sequence

from .cards import digest_text
from .db import Database, json_dump, json_load, utc_now
from .dialogue_analysis import _digest, _exact, _id, _sha, _text


COMMAND_VERSION = "hapa.narrative-thread-command.v1"
RECORD_VERSION = "hapa.narrative-thread-record.v1"
PROJECTION_VERSION = "hapa.narrative-thread-projection.v1"
REPLAY_VERSION = "hapa.narrative-thread-replay.v1"
HISTORY_VERSION = "hapa.narrative-thread-history.v1"
THREAD_TYPES = {"milieu", "inquiry", "character", "event", "promise", "question"}

AUTHORITY = {
    "layer": "narrative-thread-ledger",
    "literaryJudgmentAutomated": False,
    "sourceTruthPreserved": True,
    "storyObjectsMutated": False,
    "manuscriptHeadMutated": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
    "reversibleByAppend": True,
}
TRUTH_BOUNDARY = (
    "Narrative promise, question, and M.I.C.E. thread states are evidence-bound interpretive claims. "
    "Deterministic alerts report only explicit state, scene-gap, assessment, and scale metadata; they are not "
    "literary judgments. Records never mutate scenes, semantic or temporal models, manuscript heads, or canon."
)


class NarrativeThreadError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code, self.status = code, status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _confidence(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= float(value) <= 1:
        raise NarrativeThreadError("narrative_thread_contract_invalid", f"{path} must be between zero and one", status=400)
    return float(value)


def _provenance(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, {"actorId", "actorType", "executionId", "runId", "providerId", "modelId", "invocationId", "method", "methodVersion", "truthStatus"}, path)
    _id(item["actorId"], f"{path}.actorId")
    for key in ("executionId", "runId", "providerId", "modelId", "invocationId"):
        _id(item[key], f"{path}.{key}", nullable=True)
    _id(item["method"], f"{path}.method"); _id(item["methodVersion"], f"{path}.methodVersion")
    if item["actorType"] == "human":
        valid = item["actorId"].startswith("human:") and item["truthStatus"] == "human-interpretation" and all(item[key] is None for key in ("providerId", "modelId", "invocationId"))
    elif item["actorType"] == "provider-model":
        valid = item["truthStatus"] == "provider-hypothesis" and all(item[key] is not None for key in ("executionId", "runId", "providerId", "modelId", "invocationId"))
    elif item["actorType"] == "deterministic-extractor":
        valid = item["actorId"].startswith("system:") and item["executionId"] is not None and item["truthStatus"] == "deterministic-candidate" and all(item[key] is None for key in ("providerId", "modelId", "invocationId"))
    else:
        valid = False
    if not valid:
        raise NarrativeThreadError("narrative_thread_provenance_invalid", "thread provenance is incomplete or falsely labeled", status=400)
    return item


def _span(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, {"evidenceId", "projectId", "manuscriptVersionId", "manuscriptDigest", "chunkId", "chunkDigest", "startOffset", "endOffset", "quote", "quoteDigest", "role", "truthStatus", "recordDigest"}, path)
    for key in ("evidenceId", "projectId", "manuscriptVersionId", "chunkId"):
        _id(item[key], f"{path}.{key}")
    for key in ("manuscriptDigest", "chunkDigest", "quoteDigest", "recordDigest"):
        _sha(item[key], f"{path}.{key}")
    if item["role"] not in {"opening", "progress", "payoff", "alert-context"} or item["truthStatus"] != "source-text":
        raise NarrativeThreadError("narrative_thread_evidence_invalid", "thread evidence must be exact role-labeled source text", status=400)
    if any(isinstance(item[key], bool) or not isinstance(item[key], int) or item[key] < 0 for key in ("startOffset", "endOffset")) or item["startOffset"] >= item["endOffset"]:
        raise NarrativeThreadError("narrative_thread_evidence_invalid", "evidence offsets must form a non-empty Unicode span", status=400)
    _text(item["quote"], f"{path}.quote", 8000)
    if item["quoteDigest"] != digest_text(item["quote"]) or item["recordDigest"] != _digest({key: val for key, val in item.items() if key != "recordDigest"}):
        raise NarrativeThreadError("narrative_thread_evidence_digest_mismatch", "thread evidence digest mismatch", status=400)
    return item


def _binding(value: Any, path: str) -> dict[str, Any] | None:
    if value is None:
        return None
    item = _exact(value, {"id", "recordDigest"}, path)
    _id(item["id"], f"{path}.id"); _sha(item["recordDigest"], f"{path}.recordDigest")
    return item


def validate_narrative_thread_command(value: Mapping[str, Any]) -> dict[str, Any]:
    command = _exact(value, {"schemaVersion", "recordId", "threadId", "expectedParentRecordId", "expectedParentRecordDigest", "operation", "threadTypes", "parentThreadId", "title", "statement", "sceneBinding", "semanticBinding", "temporalBinding", "evidence", "certainty", "confidence", "scopeLevel", "payoffScale", "payoffAssessment", "dormantSceneGap", "provenance", "rationale"}, "narrativeThreadCommand")
    if command["schemaVersion"] != COMMAND_VERSION:
        raise NarrativeThreadError("narrative_thread_contract_invalid", "unsupported thread command version", status=400)
    for key in ("recordId", "threadId"):
        _id(command[key], f"narrativeThreadCommand.{key}")
    _id(command["expectedParentRecordId"], "narrativeThreadCommand.expectedParentRecordId", nullable=True)
    _sha(command["expectedParentRecordDigest"], "narrativeThreadCommand.expectedParentRecordDigest", nullable=True)
    if (command["expectedParentRecordId"] is None) is not (command["expectedParentRecordDigest"] is None):
        raise NarrativeThreadError("narrative_thread_parent_invalid", "parent ID and digest must be paired", status=400)
    if command["operation"] not in {"open", "progress", "payoff"}:
        raise NarrativeThreadError("narrative_thread_operation_invalid", "thread state must be open, progress, or payoff", status=400)
    if not isinstance(command["threadTypes"], list) or not command["threadTypes"] or command["threadTypes"] != sorted(set(command["threadTypes"])) or not set(command["threadTypes"]).issubset(THREAD_TYPES):
        raise NarrativeThreadError("narrative_thread_types_invalid", "thread types must be a unique ordered M.I.C.E./promise/question set", status=400)
    _id(command["parentThreadId"], "narrativeThreadCommand.parentThreadId", nullable=True)
    _text(command["title"], "narrativeThreadCommand.title", 240); _text(command["statement"], "narrativeThreadCommand.statement", 2000)
    scene = _exact(command["sceneBinding"], {"sceneId", "sceneRevisionId", "sceneRevisionDigest", "sceneOrdinal"}, "narrativeThreadCommand.sceneBinding")
    _id(scene["sceneId"], "sceneBinding.sceneId"); _id(scene["sceneRevisionId"], "sceneBinding.sceneRevisionId"); _sha(scene["sceneRevisionDigest"], "sceneBinding.sceneRevisionDigest")
    if isinstance(scene["sceneOrdinal"], bool) or not isinstance(scene["sceneOrdinal"], int) or scene["sceneOrdinal"] < 1:
        raise NarrativeThreadError("narrative_thread_scene_invalid", "scene ordinal must be positive", status=400)
    _binding(command["semanticBinding"], "semanticBinding"); _binding(command["temporalBinding"], "temporalBinding")
    if not isinstance(command["evidence"], list) or not command["evidence"]:
        raise NarrativeThreadError("narrative_thread_evidence_invalid", "thread state requires exact evidence", status=400)
    evidence = [_span(raw, f"narrativeThreadCommand.evidence[{index}]") for index, raw in enumerate(command["evidence"])]
    if [item["evidenceId"] for item in evidence] != sorted(set(item["evidenceId"] for item in evidence)):
        raise NarrativeThreadError("narrative_thread_evidence_invalid", "evidence IDs must be unique and ordered", status=400)
    required_role = {"open": "opening", "progress": "progress", "payoff": "payoff"}[command["operation"]]
    if required_role not in {item["role"] for item in evidence}:
        raise NarrativeThreadError("narrative_thread_evidence_invalid", "state transition lacks same-role evidence", status=400)
    if command["certainty"] not in {"confirmed", "hypothesis"}:
        raise NarrativeThreadError("narrative_thread_certainty_invalid", "unsupported certainty", status=400)
    _confidence(command["confidence"], "narrativeThreadCommand.confidence")
    for key in ("scopeLevel", "payoffScale"):
        if command[key] is not None and (isinstance(command[key], bool) or not isinstance(command[key], int) or not 1 <= command[key] <= 5):
            raise NarrativeThreadError("narrative_thread_scale_invalid", "thread scope/payoff scale must be one to five", status=400)
    if command["scopeLevel"] is None or (command["operation"] != "payoff" and command["payoffScale"] is not None):
        raise NarrativeThreadError("narrative_thread_scale_invalid", "all states retain scope; only payoff supplies payoff scale", status=400)
    if command["payoffAssessment"] not in ({"not-applicable"} if command["operation"] != "payoff" else {"fulfilled", "partial", "false-promise", "uncertain"}):
        raise NarrativeThreadError("narrative_thread_payoff_invalid", "payoff assessment conflicts with operation", status=400)
    if isinstance(command["dormantSceneGap"], bool) or not isinstance(command["dormantSceneGap"], int) or command["dormantSceneGap"] < 1:
        raise NarrativeThreadError("narrative_thread_alert_policy_invalid", "dormant scene gap must be positive", status=400)
    provenance = _provenance(command["provenance"], "narrativeThreadCommand.provenance")
    if command["certainty"] == "confirmed" and provenance["actorType"] != "human":
        raise NarrativeThreadError("narrative_thread_authority_invalid", "machine thread claims must remain hypotheses", status=409)
    _text(command["rationale"], "narrativeThreadCommand.rationale", 2000)
    return command


def _scene_digest(row: Mapping[str, Any]) -> str:
    return _digest({key: row[key] for key in ("id", "story_object_id", "revision_number", "parent_revision_id", "payload_json", "source_refs_json", "truth_status", "confidence", "derived_by", "actor_id", "created_at")})


class NarrativeThreadStore:
    def __init__(self, db: Database):
        self.db = db
        self.db.connection.executescript("""
        CREATE TABLE IF NOT EXISTS narrative_thread_records(sequence INTEGER PRIMARY KEY AUTOINCREMENT,id TEXT UNIQUE NOT NULL,project_id TEXT NOT NULL REFERENCES projects(id),thread_id TEXT NOT NULL,record_number INTEGER NOT NULL,parent_record_id TEXT REFERENCES narrative_thread_records(id),record_json TEXT NOT NULL,record_digest TEXT NOT NULL,command_digest TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(project_id,record_number),UNIQUE(parent_record_id));
        CREATE TABLE IF NOT EXISTS narrative_thread_streams(project_id TEXT PRIMARY KEY REFERENCES projects(id),head_record_id TEXT REFERENCES narrative_thread_records(id),head_record_digest TEXT,head_projection_digest TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS narrative_threads_no_update BEFORE UPDATE ON narrative_thread_records BEGIN SELECT RAISE(ABORT,'Narrative thread records are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS narrative_threads_no_delete BEFORE DELETE ON narrative_thread_records BEGIN SELECT RAISE(ABORT,'Narrative thread records are append-only'); END;
        CREATE TRIGGER IF NOT EXISTS narrative_thread_stream_identity_immutable BEFORE UPDATE ON narrative_thread_streams WHEN OLD.project_id IS NOT NEW.project_id OR OLD.created_at IS NOT NEW.created_at BEGIN SELECT RAISE(ABORT,'Narrative thread stream identity is immutable'); END;
        CREATE TRIGGER IF NOT EXISTS narrative_thread_streams_no_delete BEFORE DELETE ON narrative_thread_streams BEGIN SELECT RAISE(ABORT,'Narrative thread streams are durable projections'); END;
        """)
        self.db.connection.commit()

    def _source(self, cx: sqlite3.Connection, project_id: str, evidence: Sequence[Mapping[str, Any]]) -> None:
        for span in evidence:
            if span["projectId"] != project_id:
                raise NarrativeThreadError("narrative_thread_evidence_project_mismatch", "evidence crosses project boundary", status=400)
            version = cx.execute("SELECT * FROM manuscript_versions WHERE id=? AND project_id=?", (span["manuscriptVersionId"], project_id)).fetchone()
            chunk = cx.execute("SELECT * FROM chunks WHERE id=? AND project_id=? AND manuscript_version_id=?", (span["chunkId"], project_id, span["manuscriptVersionId"])).fetchone()
            if version is None or chunk is None or version["content_digest"] != span["manuscriptDigest"] or digest_text(version["content"]) != span["manuscriptDigest"] or chunk["content_digest"] != span["chunkDigest"] or digest_text(chunk["content"]) != span["chunkDigest"] or version["content"][span["startOffset"]:span["endOffset"]] != span["quote"] or span["startOffset"] < chunk["start_offset"] or span["endOffset"] > chunk["end_offset"]:
                raise NarrativeThreadError("narrative_thread_evidence_drift", "evidence failed exact manuscript/chunk replay", status=409)

    def _external(self, cx: sqlite3.Connection, project_id: str, command: Mapping[str, Any]) -> None:
        scene = command["sceneBinding"]
        row = cx.execute("""SELECT r.* FROM story_object_revisions r JOIN story_objects o ON o.id=r.story_object_id WHERE r.id=? AND o.id=? AND o.project_id=? AND o.object_type='scene'""", (scene["sceneRevisionId"], scene["sceneId"], project_id)).fetchone()
        if row is None or _scene_digest(dict(row)) != scene["sceneRevisionDigest"]:
            raise NarrativeThreadError("narrative_thread_scene_binding_invalid", "scene revision ID/digest does not replay", status=409)
        if command["semanticBinding"] is not None:
            binding = command["semanticBinding"]
            semantic = cx.execute("""SELECT r.payload_digest,a.project_id FROM semantic_assertion_revisions r JOIN semantic_assertions a ON a.id=r.semantic_id WHERE r.id=?""", (binding["id"],)).fetchone()
            if semantic is None or semantic["project_id"] != project_id or semantic["payload_digest"] != binding["recordDigest"]:
                raise NarrativeThreadError("narrative_thread_semantic_binding_invalid", "semantic binding does not replay", status=409)
        if command["temporalBinding"] is not None:
            binding = command["temporalBinding"]
            try:
                temporal = cx.execute("SELECT project_id,record_digest FROM temporal_model_revisions WHERE revision_id=?", (binding["id"],)).fetchone()
            except sqlite3.OperationalError as error:
                raise NarrativeThreadError(
                    "narrative_thread_temporal_binding_unavailable",
                    "temporal binding requires the initialized temporal model store",
                    status=409,
                ) from error
            if temporal is None or temporal["project_id"] != project_id or temporal["record_digest"] != binding["recordDigest"]:
                raise NarrativeThreadError("narrative_thread_temporal_binding_invalid", "temporal binding does not replay", status=409)

    def _records(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all("SELECT * FROM narrative_thread_records WHERE project_id=? ORDER BY record_number", (project_id,))
        records = [json_load(row["record_json"], {}) for row in rows]
        parent_id = parent_digest = None
        for number, (row, record) in enumerate(zip(rows, records), 1):
            if (
                record.get("schemaVersion") != RECORD_VERSION
                or record.get("projectId") != project_id
                or record.get("recordId") != row["id"]
                or record.get("recordNumber") != number
                or record.get("recordNumber") != row["record_number"]
                or record.get("parentRecordId") != parent_id
                or record.get("parentRecordDigest") != parent_digest
                or record.get("recordDigest") != row["record_digest"]
                or record.get("commandDigest") != row["command_digest"]
                or record.get("authority") != AUTHORITY
                or record.get("truthBoundary") != TRUTH_BOUNDARY
                or record.get("recordDigest") != _digest({key: val for key,val in record.items() if key != "recordDigest"})
            ):
                raise NarrativeThreadError("narrative_thread_history_invalid", "thread record chain failed replay")
            validate_narrative_thread_command(record["command"])
            if record["command"]["recordId"] != record["recordId"] or record["command"]["threadId"] != row["thread_id"] or _digest(record["command"]) != record["commandDigest"]:
                raise NarrativeThreadError("narrative_thread_history_invalid", "thread command differs from its sealed record")
            self._source(self.db.connection, project_id, record["command"]["evidence"]); self._external(self.db.connection, project_id, record["command"])
            parent_id, parent_digest = record["recordId"], record["recordDigest"]
        return records

    @staticmethod
    def _state(records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        threads: dict[str, dict[str, Any]] = {}
        for record in records:
            command = record["command"]; prior = threads.get(command["threadId"])
            if command["operation"] == "open":
                if prior is not None or command["expectedParentRecordId"] is not None:
                    raise NarrativeThreadError("narrative_thread_transition_invalid", "open must create a new thread chain")
                if command["parentThreadId"] is not None:
                    parent = threads.get(command["parentThreadId"])
                    if parent is None or parent["state"] == "payoff":
                        raise NarrativeThreadError("narrative_thread_parent_invalid", "child thread requires an active parent")
                    if command["sceneBinding"]["sceneOrdinal"] < parent["sceneOrdinal"]:
                        raise NarrativeThreadError("narrative_thread_scene_order", "a child thread cannot open before its parent state")
            else:
                if prior is None or prior["state"] == "payoff" or command["expectedParentRecordId"] != prior["recordId"] or command["expectedParentRecordDigest"] != prior["recordDigest"]:
                    raise NarrativeThreadError("narrative_thread_transition_invalid", "progress/payoff must extend the active thread head")
                if command["threadTypes"] != prior["threadTypes"] or command["parentThreadId"] != prior["parentThreadId"] or command["scopeLevel"] != prior["scopeLevel"] or command["sceneBinding"]["sceneOrdinal"] < prior["sceneOrdinal"]:
                    raise NarrativeThreadError("narrative_thread_identity_drift", "thread types, nesting, scope, and scene order are durable")
                if command["operation"] == "payoff":
                    active_children = [item for item in threads.values() if item["parentThreadId"] == command["threadId"] and item["state"] != "payoff"]
                    if active_children:
                        raise NarrativeThreadError("narrative_thread_closure_order", "a parent thread cannot close before its active children")
            threads[command["threadId"]] = {"threadId":command["threadId"],"recordId":record["recordId"],"recordDigest":record["recordDigest"],"state":command["operation"],"threadTypes":command["threadTypes"],"parentThreadId":command["parentThreadId"],"title":command["title"],"statement":command["statement"],"certainty":command["certainty"],"confidence":command["confidence"],"scopeLevel":command["scopeLevel"],"payoffScale":command["payoffScale"],"payoffAssessment":command["payoffAssessment"],"sceneId":command["sceneBinding"]["sceneId"],"sceneOrdinal":command["sceneBinding"]["sceneOrdinal"],"evidenceRecordDigests":[item["recordDigest"] for item in command["evidence"]],"dormantSceneGap":command["dormantSceneGap"]}
        return threads

    def _projection(self, project_id: str, records: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        threads = self._state(records); max_scene = max((item["sceneOrdinal"] for item in threads.values()), default=0); alerts=[]
        for item in threads.values():
            common={"threadId":item["threadId"],"sceneId":item["sceneId"],"evidenceRecordDigests":item["evidenceRecordDigests"],"recordId":item["recordId"]}
            if item["state"] != "payoff" and max_scene-item["sceneOrdinal"] >= item["dormantSceneGap"]:
                alerts.append(dict(common,alertId=f"alert:dormant:{item['threadId']}",alertType="dormant",detail=f"No progress for {max_scene-item['sceneOrdinal']} scene ordinals."))
            if item["state"] == "payoff" and item["payoffAssessment"] == "false-promise":
                alerts.append(dict(common,alertId=f"alert:false-promise:{item['threadId']}",alertType="false-promise",detail="The explicitly labeled payoff assessment is false-promise."))
            if item["state"] == "payoff" and item["payoffScale"] is not None and abs(item["scopeLevel"]-item["payoffScale"]) >= 2:
                alerts.append(dict(common,alertId=f"alert:scale-mismatch:{item['threadId']}",alertType="scale-mismatch",detail=f"Explicit scope {item['scopeLevel']} and payoff scale {item['payoffScale']} differ by at least two."))
        head=records[-1] if records else None
        projection={"schemaVersion":PROJECTION_VERSION,"projectId":project_id,"headRecordId":head["recordId"] if head else None,"headRecordDigest":head["recordDigest"] if head else None,"recordCount":len(records),"threads":[threads[key] for key in sorted(threads)],"alerts":sorted(alerts,key=lambda x:x["alertId"]),"authority":copy.deepcopy(AUTHORITY),"truthBoundary":TRUTH_BOUNDARY}
        projection["projectionDigest"]=_digest(projection); return projection

    def append(self, project_id: str, command: Mapping[str, Any]) -> dict[str, Any]:
        checked=validate_narrative_thread_command(command); command_digest=_digest(checked)
        existing=self.db.one("SELECT project_id,command_digest,record_json FROM narrative_thread_records WHERE id=?",(checked["recordId"],))
        if existing:
            if existing["project_id"]!=project_id or existing["command_digest"]!=command_digest: raise NarrativeThreadError("narrative_thread_idempotency_conflict","record ID belongs to another command")
            return {"record":json_load(existing["record_json"],{}),"projection":self.projection(project_id),"idempotent":True}
        with self.db.transaction() as cx:
            if cx.execute("SELECT 1 FROM projects WHERE id=?",(project_id,)).fetchone() is None: raise NarrativeThreadError("narrative_thread_project_unknown","project does not exist",status=404)
            records=self._records(project_id); before=self._projection(project_id,records); stream=cx.execute("SELECT * FROM narrative_thread_streams WHERE project_id=?",(project_id,)).fetchone(); head=records[-1] if records else None
            expected=(head["recordId"],head["recordDigest"]) if head else (None,None)
            # Global ordering and per-thread ordering are both explicit: open uses no thread parent, while the ledger head is implicit here.
            self._source(cx,project_id,checked["evidence"]); self._external(cx,project_id,checked)
            now=utc_now(); record={"schemaVersion":RECORD_VERSION,"recordId":checked["recordId"],"projectId":project_id,"recordNumber":len(records)+1,"parentRecordId":expected[0],"parentRecordDigest":expected[1],"commandDigest":command_digest,"command":copy.deepcopy(checked),"authority":copy.deepcopy(AUTHORITY),"truthBoundary":TRUTH_BOUNDARY,"createdAt":now}; record["recordDigest"]=_digest(record)
            candidate=[*records,record]; after=self._projection(project_id,candidate)
            if stream is not None and (stream["head_record_id"]!=expected[0] or stream["head_record_digest"]!=expected[1] or stream["head_projection_digest"]!=before["projectionDigest"]): raise NarrativeThreadError("narrative_thread_projection_drift","thread stream differs from replay")
            cx.execute("INSERT INTO narrative_thread_records(id,project_id,thread_id,record_number,parent_record_id,record_json,record_digest,command_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(record["recordId"],project_id,checked["threadId"],record["recordNumber"],record["parentRecordId"],json_dump(record),record["recordDigest"],command_digest,now))
            if stream is None: cx.execute("INSERT INTO narrative_thread_streams(project_id,head_record_id,head_record_digest,head_projection_digest,created_at,updated_at) VALUES(?,?,?,?,?,?)",(project_id,record["recordId"],record["recordDigest"],after["projectionDigest"],now,now))
            else: cx.execute("UPDATE narrative_thread_streams SET head_record_id=?,head_record_digest=?,head_projection_digest=?,updated_at=? WHERE project_id=?",(record["recordId"],record["recordDigest"],after["projectionDigest"],now,project_id))
            self.db.append_event("narrative-thread.record-appended","narrative-thread",project_id,{"recordId":record["recordId"],"threadId":checked["threadId"],"operation":checked["operation"],"evidenceRecordDigests":[item["recordDigest"] for item in checked["evidence"]],"alertIds":[item["alertId"] for item in after["alerts"]],"projectionDigest":after["projectionDigest"]},actor_id=checked["provenance"]["actorId"],correlation_id=project_id,connection=cx)
        return {"record":record,"projection":after,"idempotent":False}

    def projection(self,project_id:str)->dict[str,Any]:
        if self.db.one("SELECT 1 FROM projects WHERE id=?",(project_id,)) is None:
            raise NarrativeThreadError("narrative_thread_project_unknown","project does not exist",status=404)
        records=self._records(project_id); projection=self._projection(project_id,records); stream=self.db.one("SELECT * FROM narrative_thread_streams WHERE project_id=?",(project_id,))
        if records and (stream is None or stream["head_record_id"]!=projection["headRecordId"] or stream["head_record_digest"]!=projection["headRecordDigest"] or stream["head_projection_digest"]!=projection["projectionDigest"]): raise NarrativeThreadError("narrative_thread_projection_drift","thread projection head drifted")
        return projection

    def history(self,project_id:str)->dict[str,Any]:
        records=self._records(project_id) if self.db.one("SELECT 1 FROM projects WHERE id=?",(project_id,)) is not None else None
        if records is None:
            raise NarrativeThreadError("narrative_thread_project_unknown","project does not exist",status=404)
        history={"schemaVersion":HISTORY_VERSION,"projectId":project_id,"recordCount":len(records),"records":records,"authority":copy.deepcopy(AUTHORITY),"truthBoundary":TRUTH_BOUNDARY}
        history["historyDigest"]=_digest(history)
        return history

    def replay(self,project_id:str)->dict[str,Any]:
        if self.db.one("SELECT 1 FROM projects WHERE id=?",(project_id,)) is None:
            raise NarrativeThreadError("narrative_thread_project_unknown","project does not exist",status=404)
        try:
            projection=self.projection(project_id); healthy=True; observations=[{"code":"history-source-bindings","passed":True,"detail":"Record, scene, source, semantic, and temporal bindings replayed."},{"code":"closure-order","passed":True,"detail":"Nested thread closure order replayed."},{"code":"projection-head","passed":True,"detail":"Projection head matches immutable history."}]
        except NarrativeThreadError as error:
            projection=None; healthy=False; observations=[{"code":error.code,"passed":False,"detail":str(error)}]
        replay={"schemaVersion":REPLAY_VERSION,"projectId":project_id,"healthy":healthy,"projection":projection,"observations":observations,"authority":copy.deepcopy(AUTHORITY),"truthBoundary":TRUTH_BOUNDARY}; replay["replayDigest"]=_digest(replay); return replay


__all__=["AUTHORITY","COMMAND_VERSION","HISTORY_VERSION","NarrativeThreadError","NarrativeThreadStore","PROJECTION_VERSION","RECORD_VERSION","REPLAY_VERSION","validate_narrative_thread_command"]
