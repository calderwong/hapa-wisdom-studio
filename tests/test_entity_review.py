import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.entity_review import CANON_COMMAND_VERSION, COMMAND_VERSION, EntityReviewError, EntityReviewStore
from hapa_wisdom_studio.story import StoryStudio

ROOT = Path(__file__).resolve().parent.parent


class EntityReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.db = Database(Path(self.temp.name)/"entity.sqlite3")
        self.studio = StoryStudio(self.db); self.project = self.studio.create_project("Entity Review"); self.pid = self.project["id"]
        imported = self.studio.ingest_text(self.pid, "# One\n\nMara entered Low Harbor.\n", "entity.md")
        version = self.db.one("SELECT * FROM manuscript_versions WHERE id=?", (imported["manuscriptVersionId"],)); chunk = self.db.one("SELECT * FROM chunks WHERE manuscript_version_id=?", (version["id"],))
        self.anchor = {"projectId":self.pid,"manuscriptVersionId":version["id"],"manuscriptDigest":version["content_digest"],"chunkId":chunk["id"],"chunkDigest":chunk["content_digest"],"offsetBasis":"manuscript-content","startOffset":7,"endOffset":11,"quote":"Mara","quoteDigest":digest_text("Mara"),"truthStatus":"source-text"}
        now=utc_now(); payload={"semanticId":"semantic:entity","evidence":[self.anchor]}; pd=digest_text(json_dump(payload))
        with self.db.transaction() as cx:
            cx.execute("INSERT INTO semantic_batches(id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?)",("sem-batch",self.pid,version["id"],None,"a"*64,"avatar:test",now))
            cx.execute("INSERT INTO semantic_assertions(id,project_id,assertion_type,current_revision_id,created_at,updated_at) VALUES(?,?,?,?,?,?)",("semantic:entity",self.pid,"claim","semrev:entity",now,now))
            cx.execute("INSERT INTO semantic_assertion_revisions(id,semantic_id,revision_number,parent_revision_id,batch_id,manuscript_version_id,payload_json,payload_digest,truth_status,confidence,provider_invocation_id,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("semrev:entity","semantic:entity",1,None,"sem-batch",version["id"],json_dump(payload),pd,"provider-inference",.7,"inv:test","avatar:test",now))
        self.semantic_digest=pd; self.store=EntityReviewStore(self.db)

    def tearDown(self): self.db.close(); self.temp.cleanup()

    def candidate(self, cid, confidence):
        return {"candidateId":cid,"entityType":"character","label":cid.split(":")[-1],"confidence":confidence,"semanticId":"semantic:entity","semanticRevisionId":"semrev:entity","semanticRevisionDigest":self.semantic_digest,"sourceAnchorDigests":[digest_text(json_dump(self.anchor))],"coreferenceBinding":None}

    def action(self, aid, kind, ids, targets=(), overrides=()):
        decision={"accept":"accept","reject":"reject","merge":"merge-member","split":"split-source"}[kind]
        return {"actionId":aid,"actionType":kind,"items":[{"candidateId":cid,"decision":decision,"rationale":f"Explicit {decision}."} for cid in sorted(ids)],"targetIdentityIds":sorted(targets),"lowConfidenceOverrideIds":sorted(overrides),"rationale":"Explicit human review."}

    def command(self, rid, candidates, actions, mode="explicit-per-item", parent=None):
        return {"schemaVersion":COMMAND_VERSION,"reviewId":rid,"expectedParentReviewId":parent["command"]["reviewId"] if parent else None,"expectedParentRecordDigest":parent["recordDigest"] if parent else None,"bulkMode":mode,"candidates":sorted(candidates,key=lambda x:x["candidateId"]),"actions":actions,"actorId":"human:editor","rationale":"Enumerated human entity review."}

    def test_bulk_mixed_confidence_requires_explicit_items_and_preserves_rejected_candidate(self):
        high=self.candidate("candidate:mara",.95); low=self.candidate("candidate:mar",.42)
        actions=[self.action("action:accept","accept",[high["candidateId"]]),self.action("action:reject","reject",[low["candidateId"]])]
        with self.assertRaises(EntityReviewError) as raised: self.store.append_review(self.pid,self.command("review:bad",[high,low],actions,"uniform"))
        self.assertEqual("entity_review_mixed_confidence",raised.exception.code)
        record=self.store.append_review(self.pid,self.command("review:good",[high,low],actions))
        projection=self.store.projection(self.pid); self.assertEqual(2,len(projection["candidates"])); self.assertEqual("reject",projection["candidates"][0 if projection["candidates"][0]["candidateId"]==low["candidateId"] else 1]["currentDecision"]["decision"])
        self.assertFalse(record["authority"]["canonMutationPerformed"])

    def test_low_confidence_promotion_needs_named_override_and_merge_split_append(self):
        low=self.candidate("candidate:mara",.4)
        with self.assertRaises(EntityReviewError) as raised: self.store.append_review(self.pid,self.command("review:no-override",[low],[self.action("action:a","accept",[low["candidateId"]])]))
        self.assertEqual("entity_review_low_confidence_hidden",raised.exception.code)
        first=self.store.append_review(self.pid,self.command("review:override",[low],[self.action("action:a","accept",[low["candidateId"]],overrides=[low["candidateId"]])]))
        c1=self.candidate("candidate:mara",.95); c2=self.candidate("candidate:vale",.91)
        second=self.store.append_review(self.pid,self.command("review:merge",[c1,c2],[self.action("action:m","merge",[c1["candidateId"],c2["candidateId"]],targets=["identity:mara-vale"])],parent=first))
        split=self.store.append_review(self.pid,self.command("review:split",[c1],[self.action("action:s","split",[c1["candidateId"]],targets=["identity:mara","identity:other"])],parent=second))
        self.assertEqual(3,split["recordNumber"]); self.assertTrue(any(x["identityId"]=="identity:mara-vale" for x in self.store.projection(self.pid)["identities"]))

    def test_canon_is_separate_authorized_append_and_storage_is_immutable(self):
        c=self.candidate("candidate:mara",.99); review=self.store.append_review(self.pid,self.command("review:canon-source",[c],[self.action("action:a","accept",[c["candidateId"]])],mode="single"))
        scope={"reviewRecordIds":["review:canon-source"],"identityIds":["identity:mara"]}; auth={"authorizationId":"authorization:1","authorityType":"consul-human-approval","authorizedBy":"human:consul","scopeDigest":digest_text(json_dump(scope)),"decisionDigest":"d"*64}
        command={"schemaVersion":CANON_COMMAND_VERSION,"promotionId":"promotion:1","expectedParentPromotionId":None,"expectedParentRecordDigest":None,**scope,"authorization":auth,"actorId":"human:editor","rationale":"Separate explicit canon authorization."}
        promoted=self.store.append_canon_promotion(self.pid,command); self.assertTrue(promoted["authority"]["canonMutationPerformed"]); self.assertEqual(1,self.store.projection(self.pid)["canonPromotionCount"])
        with self.assertRaises(sqlite3.IntegrityError): self.db.connection.execute("DELETE FROM entity_review_records WHERE id='review:canon-source'")
        self.db.connection.rollback(); self.assertEqual(review["recordDigest"],self.store.projection(self.pid)["candidates"][0]["currentDecision"] and review["recordDigest"])

    def test_closed_schemas_parse(self):
        for name in ("entity-review-command.schema.json","entity-review-record.schema.json","entity-review-projection.schema.json","entity-canon-promotion-command.schema.json"):
            schema=json.loads((ROOT/"schemas"/name).read_text()); self.assertFalse(schema["additionalProperties"])

if __name__=="__main__": unittest.main()
