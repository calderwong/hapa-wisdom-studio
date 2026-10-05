"""Synthetic source-preservation and write-boundary regression fixtures."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.story_foundry import StoryFoundry, FoundryError, command, record, text_digest, HUMAN
from hapa_wisdom_studio.story_continuity import StoryContinuity, record_digest, data
from hapa_wisdom_studio.story_writing import StoryWriting, DOMAINS, SCHEMA
from hapa_wisdom_studio.story_continuity_surfaces import get_continuity
from test_story_continuity import page, package, wiki


class WritingTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.db=Database(Path(self.tmp.name)/'test.sqlite3')
        self.project=StoryStudio(self.db).create_project('Writing fixture')['id']
        self.store=StoryFoundry(self.db); self.c=StoryContinuity(self.db); self.w=StoryWriting(self.db)
        self.chapter=record({'id':'ch1','type':'chapter','order':1,'status':'drafted','title':'First','content':'The traveler remembers the blue door.','links':['traveler']})
        edition=page('edition','continuity-edition',{'mode':'rehearsal','completionGate':False,'books':[{'book':1,'chapterIds':['ch1']}]},rtype='plan')
        self.store.append(self.project,[package('seed',[edition,self.chapter,wiki(initialState={})])])
    def tearDown(self):
        self.db.close(); self.tmp.cleanup()
    def current(self,rid): return self.store.detail(self.project,rid)['record']
    def typed(self,rid,kind,payload):
        return record({'id':rid,'type':'plan','title':rid,'content':'Attributed draft knowledge; no canon approval.','fields':{'kind':kind,'writing':{'schemaVersion':SCHEMA,'editionId':'edition','branchId':'draft-main',**payload}}})
    def optin(self):
        self.store.append(self.project,[package('optin',[self.typed('policy','writing-policy',{'mode':'prospective-required','activationChapterDigests':{'ch1':record_digest(self.current('ch1'))},'reason':'Explicit fixture opt-in.'})])])
    def proposal(self):
        old=self.current('traveler'); new=record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')})
        data(new)['initialState']={'knowledge':{'blue-door':'A remembered blue door.'}};data(new)['disclosedAt']={'book':1,'chapter':1,'scene':1}
        return self.typed('proposal','writing-knowledge-proposal',{'reviewStatus':'pending','reason':'Source-linked candidate, needs review.','targets':[{'recordId':'traveler','expectedDigest':record_digest(old),'proposedRecord':new}],'evidence':[{'recordId':'ch1','contentDigest':text_digest(self.chapter['content']),'quote':self.chapter['content']}],'sourcePins':{'ch1':record_digest(self.current('ch1'))},'requiredForContinuation':True,'provenance':{'sourceCut':'exact-fixture-cut'}})
    def batch(self,status='ready'):
        changed=copy.deepcopy(self.chapter); changed['content']='The traveler rests beside the blue door.'
        cp=page('cp','continuity-scene-checkpoint',{'editionId':'edition','reader':{'book':1,'chapter':1,'scene':1},'chapterId':'ch1','chapterDigest':record_digest(changed),'eventIds':[],'introducedIds':[],'usedIds':['traveler'],'status':'ready'},rtype='plan')
        tx=self.typed('tx','writing-transaction',{'chapterId':'ch1','chapterDigest':record_digest(changed),'checkpointIds':['cp'],'inputPins':{'traveler':record_digest(self.current('traveler')),'edition':record_digest(self.current('edition'))},'changes':{'cp':record_digest(cp)},'coverage':{k:{'disposition':'unchanged','reason':'Fixture quiet scene: checked explicitly.','recordIds':[]} for k in DOMAINS},'proposalIds':[],'status':status,'review':{'actorLabel':'fixture editor','disposition':'draft-checked','reason':'Scoped declaration review only.'},'outbox':[]})
        req=package('write',[changed,cp,tx]); req['data']['package']['expectedRecordDigests']={'ch1':record_digest(self.current('ch1'))};return req
    def test_prospective_gate_atomic_save_and_exact_retry(self):
        self.optin(); req=self.batch(); incomplete=copy.deepcopy(req);incomplete['data']['package']['records'].pop()
        before=self.store.events(self.project)
        with self.assertRaisesRegex(FoundryError,'together'): self.store.append(self.project,[incomplete])
        self.assertEqual(before,self.store.events(self.project))
        self.assertEqual(1,self.store.append(self.project,[req])['appended'])
        self.assertEqual(1,self.store.append(self.project,[req])['deduplicated'])
        self.assertEqual(self.chapter['content'],self.store.detail(self.project,'ch1')['history'][0]['content'])
        self.assertTrue(self.store.replay(self.project)['ok'])
    def test_unknown_coverage_saves_only_as_blocked(self):
        self.optin();req=self.batch();tx=req['data']['package']['records'][-1];tx['fields']['writing']['coverage']['items']['disposition']='unknown'
        with self.assertRaisesRegex(FoundryError,'Unresolved coverage'): self.store.append(self.project,[req])
        tx['fields']['writing']['status']='blocked';self.store.append(self.project,[req])
        self.assertFalse(self.w.packet(self.project,'edition','ch1')['continuation']['allowed'])
    def test_stale_dependency_and_later_failure_roll_back(self):
        self.optin();req=self.batch();req['data']['package']['records'][-1]['fields']['writing']['inputPins']['traveler']='0'*64
        before=self.store.events(self.project)
        with self.assertRaisesRegex(FoundryError,'changed record'): self.store.append(self.project,[req])
        bad=command('note-added','bad',{'recordId':'absent','body':'bad','supersedesEventId':None})
        with self.assertRaises(FoundryError): self.store.append(self.project,[self.batch(),bad])
        self.assertEqual(before,self.store.events(self.project))
    def test_pending_proposal_is_not_state_and_blocks_only_its_branch(self):
        self.store.append(self.project,[package('propose',[self.proposal()])])
        self.assertEqual({},self.c.state(self.project,'edition','traveler')['state']['knowledge'])
        p=self.w.packet(self.project,'edition','ch1');self.assertFalse(p['continuation']['allowed']);self.assertEqual('prepared-not-delivered-or-read',p['receipt'])
        self.assertTrue(self.w.packet(self.project,'edition','ch1',branch_id='unrelated-draft')['continuation']['allowed'])
        self.assertTrue(self.w.packet(self.project,'edition','ch1',as_of=1)['continuation']['allowed'])
    def test_review_needs_human_exact_proposal_atomic_targets(self):
        self.store.append(self.project,[package('propose',[self.proposal()])]);p=self.proposal();p['fields']['writing']['reviewStatus']='accepted-draft';target=p['fields']['writing']['targets'][0]
        req=package('accept',[target['proposedRecord'],p]);req['data']['package']['expectedRecordDigests']={'proposal':record_digest(self.current('proposal')),'traveler':target['expectedDigest']}
        with self.assertRaisesRegex(FoundryError,'human'):self.store.append(self.project,[req])
        self.store.append(self.project,[req],actor=HUMAN)
        self.assertEqual(1,len(self.c.state(self.project,'edition','traveler')['state']['knowledge']))
        self.assertEqual({},self.c.state(self.project,'edition','traveler',as_of=2)['state']['knowledge'])
        self.assertFalse(self.store.events(self.project)[-1]['authority']['canonMutationPerformed']);self.assertTrue(self.store.replay(self.project)['ok'])
    def test_ready_write_cannot_ignore_pending_reliance(self):
        self.optin();self.store.append(self.project,[package('propose',[self.proposal()])])
        with self.assertRaisesRegex(FoundryError,'pending knowledge'):self.store.append(self.project,[self.batch()])
    def test_ready_write_cannot_ignore_new_proposal_in_same_package(self):
        self.optin();req=self.batch();req['data']['package']['records'].append(self.proposal())
        # Use evidence outside changed prose so the dependency gate is exercised.
        proposal=req['data']['package']['records'][-1]['fields']['writing']
        proposal['evidence']=[{'recordId':'traveler','contentDigest':text_digest(self.current('traveler')['content']),'quote':self.current('traveler')['content']}]
        proposal['sourcePins']={'traveler':record_digest(self.current('traveler'))}
        with self.assertRaisesRegex(FoundryError,'pending knowledge'):self.store.append(self.project,[req])
    def test_packet_follows_declared_chapter_prerequisites(self):
        ch0=record({'id':'ch0','type':'chapter','order':1,'title':'Earlier','content':'Earlier exact prose.'})
        changed=copy.deepcopy(self.chapter);changed['order']=2;changed['fields']['prerequisites']=['ch0']
        self.store.append(self.project,[package('prerequisite',[ch0,changed])])
        packet=self.w.packet(self.project,'edition','ch1')
        self.assertIn('ch0',packet['recordPins'])
        self.assertEqual('Earlier exact prose.',next(r['content'] for r in packet['records'] if r['id']=='ch0'))
    def test_current_packet_detects_post_commit_dependency_drift(self):
        self.optin();self.store.append(self.project,[self.batch()]);old=self.current('traveler')
        new=record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')});new['content']='A changed supporting description.'
        self.store.append(self.project,[command('record-revised','drift',{'record':new,'expectedRecordDigest':record_digest(old),'reason':'Fixture dependency drift'})])
        p=self.w.packet(self.project,'edition','ch1')
        self.assertIn('stale-writing-basis',{b['code'] for b in p['continuation']['blockers']})
    def test_policy_cannot_be_disabled_by_kind_change(self):
        self.optin();old=self.current('policy');new=record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')});new['fields']['kind']='ordinary'
        with self.assertRaisesRegex(FoundryError,'cannot be removed'):self.store.append(self.project,[command('record-revised','disable',{'record':new,'expectedRecordDigest':record_digest(old),'reason':'Bypass attempt'})])
    def test_packet_reports_stale_proposal_source_and_closed_query(self):
        self.store.append(self.project,[package('propose',[self.proposal()])]);new=copy.deepcopy(self.chapter);new['content']='The source changed.'
        self.store.append(self.project,[command('record-revised','change',{'record':new,'expectedRecordDigest':record_digest(self.current('ch1')),'reason':'Fixture source drift'})])
        p=get_continuity(self.db,self.project,['writing-packet'],{'editionId':['edition'],'chapterId':['ch1']})
        self.assertIn('stale-proposal-source',{b['code'] for b in p['continuation']['blockers']})
        self.assertFalse(p['coverage']['truncated']);self.assertIn('traveler',p['recordPins'])
        with self.assertRaises(FoundryError):get_continuity(self.db,self.project,['writing-packet'],{'editionId':['edition'],'chapterId':['ch1'],'path':['/tmp/no']})
    def test_wiki_search_payload_uses_disclosure_safe_revision(self):
        old=self.current('traveler');new=record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')});new['content']='Future secret phrase.'
        self.store.append(self.project,[command('record-revised','future',{'record':new,'expectedRecordDigest':record_digest(old),'reason':'Later authored disclosure'})])
        self.assertEqual('Future secret phrase.',self.c.projection(self.project)['wiki'][0]['searchText'])
        self.assertNotIn('Future secret',self.c.projection(self.project,cut=(1,1,1))['wiki'][0]['searchText'])

    def test_temporal_transition_preserves_before_at_after_and_editorial_revision(self):
        from test_story_continuity import event
        from hapa_wisdom_studio.story_continuity import replay_state
        start=event('entry',10,1);data(start)['reader']['scene']=2
        end=event('exit',20,1,causes=['entry']);data(end)['reader']['scene']=3
        data(start)['deltas']=[{'characterId':'traveler','field':'conditions','op':'set','key':'captivity','expected':None,'value':'Captive at this local story interval.','reason':'Synthetic evidenced entry.','evidence':[]}]
        data(end)['deltas']=[{'characterId':'traveler','field':'conditions','op':'remove','key':'captivity','expected':'Captive at this local story interval.','value':None,'reason':'Synthetic endpoint closes applicability, never erases earlier truth.','evidence':[]}]
        self.store.append(self.project,[package('interval',[start,end])])
        for cut,wanted in [((1,1,1),False),((1,1,2),True),((1,1,3),False),((1,2,1),False)]:
            state=self.c.state(self.project,'edition','traveler',cut=cut)
            self.assertEqual(wanted,'captivity' in state['state']['conditions']);self.assertEqual([],state['conflicts'])
        for seq,wanted in [(9,False),(10,True),(19,True),(20,False),(21,False)]:
            self.assertEqual(wanted,'captivity' in self.c.state(self.project,'edition','traveler',sequence=seq)['state']['conditions'])
        old=self.current('exit');new=record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')});new['content']='Later editorial annotation; same story transition.'
        self.store.append(self.project,[command('record-revised','editorial',{'record':new,'expectedRecordDigest':record_digest(old),'reason':'Attribution correction only'})])
        self.assertEqual(old['content'],self.c.detail(self.project,'exit',as_of=2)['record']['content'])
        self.assertIn('captivity',self.c.state(self.project,'edition','traveler',as_of=2,cut=(1,1,2))['state']['conditions'])

    def test_interdependent_proposals_require_atomic_review_group(self):
        first=self.proposal();second=copy.deepcopy(first);second['id']='proposal-2';second['title']='Second aspect of the same temporal bundle'
        for p in (first,second):p['fields']['writing']['provenance']['reviewGroupIds']=['proposal','proposal-2']
        self.store.append(self.project,[package('group',[first,second])])
        accepted=copy.deepcopy(first);accepted['fields']['writing']['reviewStatus']='accepted-draft';target=accepted['fields']['writing']['targets'][0]
        req=package('group-one',[target['proposedRecord'],accepted]);req['data']['package']['expectedRecordDigests']={'traveler':target['expectedDigest'],'proposal':record_digest(self.current('proposal'))}
        with self.assertRaisesRegex(FoundryError,'atomically'):self.store.append(self.project,[req],actor=HUMAN)
        second['fields']['writing']['reviewStatus']='accepted-draft';req['data']['package']['records'].append(second);req['data']['package']['expectedRecordDigests']['proposal-2']=record_digest(self.current('proposal-2'))
        self.store.append(self.project,[req],actor=HUMAN);self.assertEqual('A remembered blue door.',self.c.state(self.project,'edition','traveler')['state']['knowledge']['blue-door'])


if __name__=='__main__':unittest.main()
