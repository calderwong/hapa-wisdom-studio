from __future__ import annotations

import copy
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.story_foundry import StoryFoundry, FoundryError, PACKAGE, HUMAN, command, digest, text_digest
from hapa_wisdom_studio.story_foundry_cli import main
from hapa_wisdom_studio.story_foundry_surfaces import get_foundry, post_foundry


def package_request(package_id="fixture-1", records=None):
    package = {"schemaVersion": PACKAGE, "packageId": package_id, "title": "A synthetic bridge story",
               "summary": "A wholly public synthetic fixture.", "sources": [], "records": records or [
                   {"id": "blue", "type": "character", "title": "Blue", "content": "Keeps the bridge open.",
                    "fields": {"honor": "Consent survives urgency", "humor": "Dry"}},
                   {"id": "ch-1", "type": "chapter", "title": "A bridge", "order": 1,
                    "status": "drafted", "content": "The bridge rang. Blue waited for permission.", "links": ["blue"]},
                   {"id": "ch-2", "type": "chapter", "title": "The other bank", "order": 2,
                    "status": "planned", "content": "", "fields": {"prerequisites": ["ch-1"]}},
                   {"id": "q-1", "type": "question", "title": "What did the river sound like?", "status": "open", "content": "An optional personal question."}
               ]}
    return command("package-imported", "package-" + package_id, {"package": package, "sourceDigest": text_digest(json.dumps(package)), "actorLabel": "Synthetic author"})


class FoundryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="foundry-fixture-")
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        self.db = Database(self.db_path)
        self.project = StoryStudio(self.db).create_project("Synthetic foundry")['id']
        self.other = StoryStudio(self.db).create_project("Other project")['id']
        self.store = StoryFoundry(self.db)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_package_atomicity_dedupe_scope_and_immutability(self):
        protected = {table: self.db.all("SELECT * FROM " + table) for table in ["manuscript_versions", "story_objects", "card_revisions"]}
        request = package_request()
        first = self.store.append(self.project, [request])
        self.assertEqual(1, first['appended'])
        self.assertEqual(1, self.store.append(self.project, [request])['deduplicated'])
        changed = copy.deepcopy(request);changed['data']['package']['title'] = 'Changed'
        with self.assertRaises(FoundryError):self.store.append(self.project, [changed])
        bad = command('note-added', 'bad-note', {'recordId':'missing', 'body':'A note', 'supersedesEventId':None})
        with self.assertRaises(FoundryError):self.store.append(self.other, [package_request(), bad])
        self.assertEqual([], self.store.events(self.other))
        with self.assertRaises(FoundryError):self.store.detail(self.other, 'ch-1')
        for sql in ['DELETE FROM story_foundry_events', "UPDATE story_foundry_events SET created_at='changed'"]:
            with self.assertRaises(sqlite3.IntegrityError):self.db.connection.execute(sql)
            self.db.connection.rollback()
        self.assertEqual(protected, {table:self.db.all('SELECT * FROM '+table) for table in protected})
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_restart_questions_answers_revisions_and_no_machine_impersonation(self):
        self.store.append(self.project, [package_request()])
        question = self.store.detail(self.project, 'q-1')['record']
        answer = command('answer-added','answer-1',{'recordId':'q-1','body':'Like rain on glass.', 'supersedesEventId':None,'questionRecordDigest':question['recordDigest']})
        with self.assertRaises(FoundryError):self.store.append(self.project,[answer])
        saved = self.store.append(self.project,[answer],actor=HUMAN)['eventIds'][0]
        correction=copy.deepcopy(answer);correction['idempotencyKey']='answer-2';correction['data'].update(body='Like rain on a tin roof.',supersedesEventId=saved)
        self.store.append(self.project,[correction],actor=HUMAN)
        with self.assertRaises(FoundryError):self.store.append(self.project,[{**answer,'idempotencyKey':'stale-answer'}],actor=HUMAN)
        self.db.close();self.db=Database(self.db_path);self.store=StoryFoundry(self.db)
        detail=self.store.detail(self.project,'q-1')
        self.assertEqual(2,len(detail['answers']));self.assertEqual('Like rain on a tin roof.',detail['answers'][-1]['body'])
        self.assertEqual(0,self.store.projection(self.project)['counts']['openQuestions'])
        updated={k:question[k] for k in ['id','type','title','content','status','order','fields','links']};updated['content']='What did the river look like?'
        self.store.append(self.project,[command('record-revised','q-revision',{'record':updated,'expectedRecordDigest':question['recordDigest'],'reason':'Clarify the question'})])
        self.assertEqual(1,self.store.projection(self.project)['counts']['openQuestions'])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_linear_resume_dependency_invalidation_and_diff_history(self):
        self.store.append(self.project,[package_request()])
        projection=self.store.projection(self.project)
        self.assertEqual('ch-2',projection['pipeline']['nextChapter']['id'])
        self.assertFalse(projection['pipeline']['workerRunning'])
        chapter={'id':'ch-2','type':'chapter','title':'The other bank','order':2,'status':'drafted', 'content':'A stranger answered.', 'fields':{'prerequisites':['ch-1']}}
        self.store.append(self.project,[package_request('fixture-2',[chapter])])
        self.assertTrue(self.store.projection(self.project)['pipeline']['completeDraft'])
        first=self.store.detail(self.project,'ch-1')['record'];revision={k:first[k] for k in ['id','type','title','content','status','order','fields','links']};revision['content']='The bridge was silent. Blue withdrew permission.'
        request=command('record-revised','ch-1-revision',{'record':revision,'expectedRecordDigest':first['recordDigest'],'reason':'Change the causal outcome'})
        self.store.append(self.project,[request])
        self.assertEqual(['ch-2'],self.store.projection(self.project)['pipeline']['staleChapterIds'])
        self.assertEqual('ch-2',self.store.projection(self.project)['pipeline']['nextChapter']['id'])
        self.assertIn('-The bridge rang.',self.store.detail(self.project,'ch-1')['comparisons'][0]['diff'])
        with self.assertRaises(FoundryError):self.store.append(self.project,[{**request,'idempotencyKey':'stale-revision'}])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_packages_cannot_fabricate_drafts_or_forward_dependencies(self):
        for record in [
            {'id':'ch-1','type':'chapter','title':'Empty','order':1,'status':'drafted','content':''},
            {'id':'ch-1','type':'chapter','title':'Cycle','order':1,'content':'Outline','fields':{'prerequisites':['ch-1']}},
            {'id':'p-1','type':'plan','title':'Bad link','content':'Text','links':['outside']},
        ]:
            with self.subTest(record=record),self.assertRaises(FoundryError):self.store.append(self.project,[package_request(records=[record])])
        self.assertEqual([],self.store.events(self.project))

    def test_notes_replies_and_corrections_survive_package_revisions(self):
        self.store.append(self.project,[package_request()])
        note=command('note-added','note-1',{'recordId':'blue','body':'Make the humor gentler.','supersedesEventId':None})
        first=self.store.append(self.project,[note],actor=HUMAN)['eventIds'][0]
        reply=command('note-added','reply-1',{'recordId':'blue','body':'I will preserve the restraint.','supersedesEventId':None,'replyToEventId':first})
        self.store.append(self.project,[reply])
        correction=command('note-added','note-2',{'recordId':'blue','body':'Keep the dry humor, with kindness.','supersedesEventId':first})
        with self.assertRaises(FoundryError):self.store.append(self.project,[correction])
        self.store.append(self.project,[correction],actor=HUMAN)
        new={'id':'blue','type':'character','title':'Blue','content':'Keeps the bridge open, without owning the crossing.'}
        self.store.append(self.project,[package_request('fixture-2',[new])])
        self.assertEqual(3,len(self.store.detail(self.project,'blue')['notes']))
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_checkpoint_recovery_is_bound_and_cli_dry_run_isolated(self):
        self.store.append(self.project,[package_request()])
        tail=self.store.projection(self.project)['tail']['digest']
        checkpoint=command('checkpoint-added','checkpoint-1',{'label':'End of first chapter','summary':'One drafted chapter.','nextAction':'Write the other bank.','recordIds':['ch-1'],'expectedTailDigest':tail})
        self.store.append(self.project,[checkpoint])
        with self.assertRaises(FoundryError):self.store.append(self.project,[{**checkpoint,'idempotencyKey':'stale-checkpoint'}])
        path=Path(self.temp.name)/'package.json';path.write_text(json.dumps(package_request('fixture-2')['data']['package']))
        before=self.store.events(self.project)
        output=io.StringIO()
        with redirect_stdout(output):code=main(['--db',str(self.db_path),'--dry-run','import','--project',self.project,'--file',str(path),'--actor-label','Fixture author'])
        self.assertEqual(0,code,output.getvalue());self.assertTrue(json.loads(output.getvalue())['dryRun'])
        self.assertEqual(before,self.store.events(self.project))
        output=io.StringIO()
        with redirect_stdout(output):code=main(['--db',str(self.db_path),'resume','--project',self.project])
        self.assertEqual(0,code,output.getvalue());self.assertEqual('ch-2',json.loads(output.getvalue())['pipeline']['nextChapter']['id'])

    def test_closed_surfaces_and_append_actor(self):
        self.store.append(self.project,[package_request()])
        parts=['v1','projects',self.project,'story-foundry']
        with self.assertRaises(FoundryError):get_foundry(self.db,parts,{'path':['/etc/passwd']})
        with self.assertRaises(FoundryError):post_foundry(self.db,parts,'',{'commands':[],'actorId':HUMAN},True)
        note=command('note-added','api-note',{'recordId':None,'body':'A global note.','supersedesEventId':None})
        post_foundry(self.db,parts,'',{'commands':[note]},False)
        self.assertEqual('requester:authenticated-api',self.store.events(self.project)[-1]['actorId'])
        self.assertEqual(4,len(get_foundry(self.db,parts,{})['records']))

    def test_human_record_changes_require_exact_package_rebase(self):
        self.store.append(self.project,[package_request()])
        old=self.store.detail(self.project,'blue')['record']
        revised={k:old[k] for k in ['id','type','title','content','status','order','fields','links']}
        revised['content']='Blue jokes only at his own expense.'
        self.store.append(self.project,[command('record-revised','human-edit',{'record':revised,'expectedRecordDigest':old['recordDigest'],'reason':'Protect the character voice'})],actor=HUMAN)
        imported=package_request('new-package',[{**revised,'content':'An integrated and explicitly rebased character.'}])
        with self.assertRaises(FoundryError):self.store.append(self.project,[imported])
        imported['data']['package']['expectedRecordDigests']={'blue':self.store.detail(self.project,'blue')['record']['recordDigest']}
        self.store.append(self.project,[imported])
        self.assertEqual(3,len(self.store.detail(self.project,'blue')['history']))
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_map_metadata_is_bounded_read_only_and_keeps_legacy_dossiers_lazy(self):
        self.store.append(self.project, [package_request()])
        before_chapter = self.store.detail(self.project, "ch-1")
        concept = {"id": "concept-map", "type": "concept", "title": "Shared curiosity", "content": "Authored proposal.",
                   "links": ["blue", "ch-1"], "fields": {"graphGroup": "next-pass", "truthLabel": "inference",
                       "chapterIds": ["ch-1"], "relationships": [{"targetId": "blue", "relation": "embodied by",
                       "rationale": "A creative suggestion.", "truthLabel": "proposal"}]}}
        large = {"id": "scene-map", "type": "plan", "title": "A proposed scene", "content": "Unabridged detail.",
                 "fields": {"graphGroup": "next-pass", "kind": "scene-proposal", "relationships": [
                     {"targetId": "ch-1", "relation": "might follow", "rationale": "x" * 11000}]}}
        legacy = {"id": "registry-map", "type": "character", "title": "Legacy seed", "content": "Source dossier.",
                  "fields": {"relationships": [{"characterId": "blue", "relationship": "Source text"}]}}
        self.store.append(self.project, [package_request("map-package", [concept, large, legacy])])
        before_events = self.store.events(self.project)
        projected = {r["id"]: r for r in self.store.projection(self.project)["records"]}
        self.assertEqual(concept["fields"], projected["concept-map"]["fields"])
        self.assertEqual(["relationships"], projected["scene-map"]["mapMetadataOmitted"])
        self.assertNotIn("relationships", projected["scene-map"]["fields"])
        self.assertNotIn("relationships", projected["registry-map"]["fields"])
        self.assertEqual(large["fields"], self.store.detail(self.project, "scene-map")["record"]["fields"])
        self.assertEqual(before_chapter, self.store.detail(self.project, "ch-1"))
        self.assertEqual(before_events, self.store.events(self.project))
        self.assertTrue(self.store.replay(self.project)["ok"])

    def test_catalog_metadata_is_lazy_in_main_projection(self):
        seed={'id':'registry-fixture','type':'character','title':'Registry seed','content':'Private local source text. '*20000,
              'fields':{'rawRegistryEntry':{'large':'source data '*20000}},'status':'reference'}
        self.store.append(self.project,[package_request(records=[seed])])
        projection=self.store.projection(self.project)
        self.assertLess(len(json.dumps(projection)),10000)
        self.assertEqual(seed['fields'],self.store.detail(self.project,'registry-fixture')['record']['fields'])


if __name__=='__main__':unittest.main()
