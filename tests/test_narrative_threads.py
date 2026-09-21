import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.narrative_threads import COMMAND_VERSION, NarrativeThreadError, NarrativeThreadStore, _scene_digest
from hapa_wisdom_studio.story import StoryStudio

ROOT=Path(__file__).resolve().parent.parent
TEXT="# One\n\nThe black bell rang. Mara crossed the gate. The chart burned. Ivo found the key. The harbor opened.\n"


class NarrativeThreadTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.db=Database(Path(self.temp.name)/"threads.sqlite3"); self.studio=StoryStudio(self.db)
        self.project=self.studio.create_project("Thread Harbor"); self.pid=self.project["id"]; imported=self.studio.ingest_text(self.pid,TEXT,"threads.md")
        self.version=self.db.one("SELECT * FROM manuscript_versions WHERE id=?",(imported["manuscriptVersionId"],)); self.chunk=self.db.one("SELECT * FROM chunks WHERE manuscript_version_id=?",(self.version["id"],)); now=utc_now(); self.scenes={}
        with self.db.transaction() as cx:
            for ordinal in range(1,6):
                sid=f"scene:{ordinal}"; rid=f"scene-revision:{ordinal}"; payload=json_dump({"ordinal":ordinal})
                cx.execute("INSERT INTO story_objects(id,project_id,object_type,stable_key,current_revision_id,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(sid,self.pid,"scene",f"scene-{ordinal}",rid,now,now))
                cx.execute("INSERT INTO story_object_revisions(id,story_object_id,revision_number,parent_revision_id,payload_json,source_refs_json,truth_status,confidence,derived_by,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(rid,sid,1,None,payload,"[]","source-derived",1.0,"test","human:test",now))
                row=dict(cx.execute("SELECT * FROM story_object_revisions WHERE id=?",(rid,)).fetchone()); self.scenes[ordinal]={"sceneId":sid,"sceneRevisionId":rid,"sceneRevisionDigest":_scene_digest(row),"sceneOrdinal":ordinal}
        self.store=NarrativeThreadStore(self.db)

    def tearDown(self): self.db.close(); self.temp.cleanup()

    @staticmethod
    def provenance(actor="human"):
        if actor=="human": return {"actorId":"human:author","actorType":"human","executionId":None,"runId":None,"providerId":None,"modelId":None,"invocationId":None,"method":"thread-review","methodVersion":"1.0.0","truthStatus":"human-interpretation"}
        return {"actorId":"avatar:thread-reader","actorType":"provider-model","executionId":"execution:1","runId":"run:1","providerId":"provider:test","modelId":"model:test","invocationId":"invocation:1","method":"thread-analysis","methodVersion":"1.0.0","truthStatus":"provider-hypothesis"}

    def evidence(self,eid,role,quote):
        start=TEXT.index(quote); item={"evidenceId":eid,"projectId":self.pid,"manuscriptVersionId":self.version["id"],"manuscriptDigest":self.version["content_digest"],"chunkId":self.chunk["id"],"chunkDigest":self.chunk["content_digest"],"startOffset":start,"endOffset":start+len(quote),"quote":quote,"quoteDigest":digest_text(quote),"role":role,"truthStatus":"source-text"}; item["recordDigest"]=digest_text(json_dump(item)); return item

    def command(self,rid,tid,operation,scene,quote,parent=None,parent_thread=None,types=None,scope=3,payoff_scale=None,assessment=None,actor="human",gap=2):
        role={"open":"opening","progress":"progress","payoff":"payoff"}[operation]
        return {"schemaVersion":COMMAND_VERSION,"recordId":rid,"threadId":tid,"expectedParentRecordId":parent["recordId"] if parent else None,"expectedParentRecordDigest":parent["recordDigest"] if parent else None,"operation":operation,"threadTypes":sorted(types or ["question"]),"parentThreadId":parent_thread,"title":f"Thread {tid}","statement":f"{operation} {tid}","sceneBinding":copy.deepcopy(self.scenes[scene]),"semanticBinding":None,"temporalBinding":None,"evidence":[self.evidence(f"evidence:{rid}",role,quote)],"certainty":"confirmed" if actor=="human" else "hypothesis","confidence":.95 if actor=="human" else .66,"scopeLevel":scope,"payoffScale":payoff_scale,"payoffAssessment":assessment or ("not-applicable" if operation!="payoff" else "fulfilled"),"dormantSceneGap":gap,"provenance":self.provenance(actor),"rationale":"Evidence-bound thread state."}

    def test_hybrid_threads_nested_closure_order_and_evidence_alerts(self):
        head=self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?",(self.pid,))["current_manuscript_version_id"]
        a=self.store.append(self.pid,self.command("thread-record:a-open","thread:a","open",1,"The black bell rang.",types=["inquiry","promise"],scope=4))["record"]
        b=self.store.append(self.pid,self.command("thread-record:b-open","thread:b","open",2,"Mara crossed the gate.",parent_thread="thread:a",types=["character","event"],scope=2))["record"]
        with self.assertRaises(NarrativeThreadError) as raised: self.store.append(self.pid,self.command("thread-record:a-early","thread:a","payoff",3,"The chart burned.",parent=a,types=["inquiry","promise"],scope=4,payoff_scale=4))
        self.assertEqual("narrative_thread_closure_order",raised.exception.code)
        bpay=self.store.append(self.pid,self.command("thread-record:b-payoff","thread:b","payoff",4,"Ivo found the key.",parent=b,parent_thread="thread:a",types=["character","event"],scope=2,payoff_scale=2))["record"]
        result=self.store.append(self.pid,self.command("thread-record:a-payoff","thread:a","payoff",5,"The harbor opened.",parent=a,types=["inquiry","promise"],scope=4,payoff_scale=1,assessment="false-promise"))
        alerts={item["alertType"]:item for item in result["projection"]["alerts"]}; self.assertIn("false-promise",alerts); self.assertIn("scale-mismatch",alerts)
        self.assertTrue(all(item["evidenceRecordDigests"] for item in alerts.values())); self.assertEqual(["inquiry","promise"],next(x for x in result["projection"]["threads"] if x["threadId"]=="thread:a")["threadTypes"])
        self.assertEqual(head,self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?",(self.pid,))["current_manuscript_version_id"]); self.assertEqual(3,bpay["recordNumber"])

    def test_dormant_alert_is_deterministic_and_cites_exact_scene(self):
        self.store.append(self.pid,self.command("record:dormant","thread:dormant","open",1,"The black bell rang.",gap=2))
        self.store.append(self.pid,self.command("record:later","thread:later","open",5,"The harbor opened.",gap=2))
        alert=next(item for item in self.store.projection(self.pid)["alerts"] if item["threadId"]=="thread:dormant"); self.assertEqual("dormant",alert["alertType"]); self.assertEqual("scene:1",alert["sceneId"]); self.assertTrue(alert["evidenceRecordDigests"])

    def test_provider_requires_full_provenance_and_remains_hypothesis(self):
        result=self.store.append(self.pid,self.command("record:provider","thread:provider","open",1,"The black bell rang.",actor="provider-model")); self.assertEqual("hypothesis",result["projection"]["threads"][0]["certainty"])
        invalid=self.command("record:bad-provider","thread:bad","open",2,"Mara crossed the gate.",actor="provider-model"); invalid["provenance"]["invocationId"]=None
        with self.assertRaises(NarrativeThreadError) as raised:self.store.append(self.pid,invalid)
        self.assertEqual("narrative_thread_provenance_invalid",raised.exception.code)

    def test_source_tamper_idempotency_append_only_and_replay_drift(self):
        command=self.command("record:stable","thread:stable","open",1,"The black bell rang."); first=self.store.append(self.pid,command); retry=self.store.append(self.pid,command); self.assertTrue(retry["idempotent"]); self.assertEqual(first["record"]["recordDigest"],retry["record"]["recordDigest"])
        bad=self.command("record:tamper","thread:tamper","open",2,"Mara crossed the gate."); bad["evidence"][0]["quote"]="fabricated"; bad["evidence"][0]["quoteDigest"]=digest_text("fabricated"); bad["evidence"][0].pop("recordDigest"); bad["evidence"][0]["recordDigest"]=digest_text(json_dump(bad["evidence"][0]))
        with self.assertRaises(NarrativeThreadError) as raised:self.store.append(self.pid,bad)
        self.assertEqual("narrative_thread_evidence_drift",raised.exception.code)
        with self.assertRaises(sqlite3.IntegrityError):self.db.connection.execute("DELETE FROM narrative_thread_records WHERE id='record:stable'")
        self.db.connection.rollback(); self.assertTrue(self.store.replay(self.pid)["healthy"])
        self.db.connection.execute("UPDATE narrative_thread_streams SET head_projection_digest=? WHERE project_id=?",("f"*64,self.pid)); self.db.connection.commit(); self.assertFalse(self.store.replay(self.pid)["healthy"])

    def test_closed_schemas_parse(self):
        for name in ("narrative-thread-command.schema.json","narrative-thread-record.schema.json","narrative-thread-projection.schema.json","narrative-thread-history.schema.json","narrative-thread-replay.schema.json"):
            schema=json.loads((ROOT/"schemas"/name).read_text()); self.assertFalse(schema["additionalProperties"])

if __name__=="__main__":unittest.main()
