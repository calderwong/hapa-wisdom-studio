from __future__ import annotations
import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from pathlib import Path
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.story_foundry import StoryFoundry, FoundryError, PACKAGE, command, text_digest, record, HUMAN
from hapa_wisdom_studio.story_continuity import StoryContinuity, SCHEMA, data, record_digest, JsonlExport, review_coverage
from hapa_wisdom_studio.story_foundry_surfaces import get_foundry, post_foundry
from hapa_wisdom_studio.story_foundry_cli import main


def page(rid, k, payload, body='Synthetic fixture.', rtype='lore'):
    return record({'id':rid,'type':rtype,'title':rid,'content':body,'status':'planned','fields':{'kind':k,'truthLabel':'fiction','continuity':{'schemaVersion':SCHEMA,**payload}}})


def package(key, records):
    p={'schemaVersion':PACKAGE,'packageId':key,'title':'Synthetic writing room','records':records}
    return command('package-imported',key,{'package':p,'sourceDigest':text_digest(json.dumps(p)),'actorLabel':'Synthetic fixture'})


def wiki(rid='traveler',**extras):
    return page(rid,'continuity-wiki',{'editionId':'edition','wikiType':'character','validFrom':{'book':1,'chapter':1,'scene':1},'validUntil':None,'sourceRecordIds':[],'references':[],**extras})


def delta(value, expected=0, field='xp',key=None):
    return {'characterId':'traveler','field':field,'op':'increment','key':key,'expected':expected,'value':value,'reason':'Synthetic explicit change.','evidence':[]}


def event(rid,seq,chapter,causes=None,deltas=None,local=100):
    return page(rid,'continuity-event',{'editionId':'edition','reader':{'book':1,'chapter':chapter,'scene':1},'coordinates':{'continuumId':'continuum','worldId':f'world-{chapter}','timelineId':'branch-a','placeId':None,'clockId':f'clock-{chapter}','referenceFrameId':None,'geo':{'frameId':'frame','axes':{'x':None,'y':2},'units':{'x':'m','y':'m'}},'localTime':{'label':'local time','value':local,'unit':'day','uncertainty':1,'interval':None}},'participants':[{'characterId':'traveler','sequence':seq,'elapsed':{'value':None,'unit':'hour'}}],'causes':causes or [],'definitions':[],'deltas':deltas or [],'evidence':[]})


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'fixture.sqlite3';self.db=Database(self.path)
        self.project=StoryStudio(self.db).create_project('Synthetic continuity')['id'];self.store=StoryFoundry(self.db);self.c=StoryContinuity(self.db)
        self.parts=['v1','projects',self.project,'story-foundry','continuity']
        self.ch1=record({'id':'ch1','type':'chapter','order':1,'status':'drafted','title':'Departure','content':'The traveler earned ten XP at the harbor.'})
        self.ch2=record({'id':'ch2','type':'chapter','order':2,'status':'drafted','title':'Arrival','content':'The traveler spent three Charge after crossing.'})
        self.edition=page('edition','continuity-edition',{'mode':'rehearsal','completionGate':False,'books':[{'book':1,'chapterIds':['ch1','ch2']}]},rtype='plan')
        self.character=wiki(initialState={'xp':0,'level':1,'resources':{'charge':5},'inventory':{'coin':3},'relationships':{'friend':'trusted'}})
        self.store.append(self.project,[package('initial',[self.ch1,self.ch2,self.edition,self.character])])
    def tearDown(self):self.db.close();self.temp.cleanup()
    def revise(self,rid,fn,key='revise'):
        old=self.store.detail(self.project,rid)['record'];r=record({k:old[k] for k in ['id','type','title','content','status','order','fields','links']});fn(r)
        self.store.append(self.project,[command('record-revised',key,{'record':r,'expectedRecordDigest':old['recordDigest'],'reason':'Preserved correction.'})]);return r
    def evidence(self,ch):return [{'recordId':ch['id'],'contentDigest':text_digest(ch['content']),'quote':ch['content']}]
    def checkpoint(self,event_ids=None,ready=False):
        return page('cp','continuity-scene-checkpoint',{'editionId':'edition','reader':{'book':1,'chapter':1,'scene':1},'chapterId':'ch1','chapterDigest':record_digest(self.ch1),'eventIds':event_ids or [],'introducedIds':['traveler'],'usedIds':[],'status':'ready' if ready else 'draft'},rtype='plan')
    def cards(self):
        with self.db.transaction() as cx:
            for n in range(160):
                cid,rev=f'TEST-{n:03}',f'revision-{n:03}';payload={'outputContract':{'contractDigest':text_digest(cid)}}
                cx.execute('INSERT INTO cards VALUES (?,?,?,?,?,?,?,?,?)',(cid,cid,'wisdom','Test','',rev,text_digest(cid),'now','now'))
                cx.execute('INSERT INTO card_revisions VALUES (?,?,?,?,?,?,?,?)',(rev,cid,1,None,json_dump(payload),'Synthetic','fixture','now'))
    def test_legacy_freeform_continuity_metadata_remains_valid(self):
        legacy={"id":"legacy","type":"character","title":"Legacy dossier","content":"Original source.","fields":{"continuity":{"priorNotes":"An older freeform dossier field."}}}
        self.store.append(self.project,[package("legacy-metadata",[legacy])]);self.assertTrue(self.store.replay(self.project)["ok"])
        self.assertEqual(1,len(self.c.projection(self.project)["wiki"]))
    def test_local_dates_do_not_override_causal_subjective_order(self):
        self.store.append(self.project,[package('journey',[event('send',1,1,local=900,deltas=[delta(10)]),event('receive',2,2,causes=['send'],local=2,deltas=[delta(-3,5,'resources','charge')])])])
        result=self.c.state(self.project,'edition','traveler')
        self.assertEqual(10,result['state']['xp']);self.assertEqual(2,result['state']['resources']['charge']);self.assertEqual(1,result['state']['level'])
        self.assertEqual(['send','receive'],[a['eventId'] for a in result['applied']]);self.assertEqual([],result['conflicts']);self.assertFalse(result['levelDerivedFromXp']);self.assertTrue(self.store.replay(self.project)['ok'])
    def test_cycle_and_subjective_collision_atomic(self):
        before=self.store.events(self.project)
        for events in [[event('a',1,1,causes=['b']),event('b',2,2)],[event('a',1,1),event('b',1,2)]]:
            with self.assertRaises(FoundryError):self.store.append(self.project,[package('bad',events)])
            self.assertEqual(before,self.store.events(self.project))
    def test_fork_inherits_exact_knowledge_cut_not_resources_or_relationships(self):
        self.store.append(self.project,[package('origin',[event('earned',1,1,deltas=[delta(10)])])])
        self.store.append(self.project,[package('fork',[wiki('sibling',forkOf={'characterId':'traveler','eventId':'earned'}),event('later',2,2,deltas=[delta(7,10)])])])
        sibling=self.c.state(self.project,'edition','sibling');self.assertEqual(10,sibling['state']['xp']);self.assertEqual({},sibling['state']['resources']);self.assertEqual({},sibling['state']['inventory']);self.assertEqual({},sibling['state']['relationships'])
        self.assertEqual(17,self.c.state(self.project,'edition','traveler')['state']['xp']);self.assertIn('promises',sibling['inheritedFrom'][0]['notInheritedFields'])
    def test_revision_history_old_replay_idempotence_and_stable_edition(self):
        req=package('earned-package',[event('earned',1,1,deltas=[delta(10)])]);self.store.append(self.project,[req]);old_seq=len(self.store.events(self.project))
        self.assertEqual(1,self.store.append(self.project,[req])['deduplicated']);self.revise('earned',lambda r:data(r)['deltas'][0].update(value=12))
        self.assertEqual(12,self.c.state(self.project,'edition','traveler')['state']['xp']);self.assertEqual(10,self.c.state(self.project,'edition','traveler',as_of=old_seq)['state']['xp'])
        self.assertEqual(2,len(self.c.detail(self.project,'earned')['history']));self.assertEqual(1,len(self.c.detail(self.project,'earned',as_of=old_seq)['history']))
        with self.assertRaises(FoundryError):self.revise('earned',lambda r:data(r).update(editionId='other'),'bad-edition')
    def test_unknown_and_conflicting_state_not_invented(self):
        self.store.append(self.project,[package('unknown',[wiki('unknown'),event('conflict',1,1,deltas=[delta(10,99)])])])
        self.assertIsNone(self.c.state(self.project,'edition','unknown')['state']['xp']);self.assertNotIn('xp',self.c.state(self.project,'edition','unknown')['knownFields'])
        result=self.c.state(self.project,'edition','traveler');self.assertEqual(0,result['state']['xp']);self.assertEqual('delta-precondition-conflict',result['conflicts'][0]['code'])
    def test_scene_ready_requires_definitions_evidence_and_atomic_notes(self):
        e=event('earned',1,1,deltas=[delta(10)]);cp=self.checkpoint(['earned'],True);before=self.store.events(self.project)
        with self.assertRaises(FoundryError):self.store.append(self.project,[package('unproved',[e,cp])])
        self.assertEqual(before,self.store.events(self.project));data(e)['coordinates']={'continuumId':None,'worldId':None,'timelineId':None,'placeId':None,'localTime':{'label':'Unknown','value':None,'unit':None}};data(e)['evidence']=self.evidence(self.ch1);data(e)['deltas'][0]['evidence']=self.evidence(self.ch1);data(cp)['usedIds']=['undefined-skill']
        with self.assertRaises(FoundryError):self.store.append(self.project,[package('undefined',[e,cp])])
        data(cp)['usedIds']=[];note=command('note-added','note',{'recordId':'cp','body':'Checked.','supersedesEventId':None});self.store.append(self.project,[package('proved',[e,cp]),note])
        self.assertTrue(self.c.projection(self.project)['checkpoints'][0]['validation']['ok']);self.revise('ch1',lambda r:r.update(content='A changed earning.'))
        self.assertFalse(self.c.projection(self.project)['checkpoints'][0]['validation']['ok']);self.assertTrue(self.store.replay(self.project)['ok'])
    def test_later_batch_failure_rolls_back_prose_event_and_owner_mirror(self):
        before=self.store.events(self.project);mirrors=self.db.all("SELECT * FROM events")
        note=command('note-added','bad-note',{'recordId':'missing','body':'Cannot attach.','supersedesEventId':None})
        with self.assertRaises(FoundryError):self.store.append(self.project,[package('temporary',[event('temporary-event',1,1)]),note])
        self.assertEqual(before,self.store.events(self.project));self.assertEqual(mirrors,self.db.all("SELECT * FROM events"))
    def test_reader_cut_no_future_event_or_updated_wiki_body_baseline(self):
        self.store.append(self.project,[package('journey',[event('early',1,1,deltas=[delta(10)]),event('secret',2,2,deltas=[delta(5,10)])])])
        self.revise('traveler',lambda r:(r.update(content='Future revelation.'),data(r)['initialState'].update(xp=900)))
        projection=self.c.projection(self.project,'edition',cut=(1,1,1));self.assertEqual(['early'],[r['id'] for r in projection['events']]);self.assertTrue(projection['disclosureGaps'])
        state=self.c.state(self.project,'edition','traveler',cut=(1,1,1));self.assertEqual(10,state['state']['xp']);self.assertEqual('secret',state['neighbors']['next'])
        detail=self.c.detail(self.project,'traveler',cut=(1,1,1));self.assertNotIn('Future',detail['record']['content']);self.assertEqual([],detail['history']);self.assertEqual([],detail['notes'])
        exported=self.c.export(self.project,'edition',cut=(1,1,1),format='jsonl').content.decode();self.assertNotIn('secret',exported);self.assertNotIn('Future revelation',exported)
        with self.assertRaises(FoundryError):self.c.detail(self.project,'secret',cut=(1,1,1))
    def test_reader_flashforward_reports_experiential_gap(self):
        self.store.append(self.project,[package('nonlinear',[event('withheld',1,2,deltas=[delta(10)]),event('flashforward',2,1,deltas=[delta(5,10)])])])
        result=self.c.state(self.project,'edition','traveler',cut=(1,1,1));self.assertEqual(0,result['state']['xp']);self.assertIn('experiential-gap',{e['code'] for e in result['conflicts']})
        self.assertEqual(10,self.c.state(self.project,'edition','traveler',sequence=1)['state']['xp'])
    def test_manifest_exact160_both_scopes_dispositions_and_staleness(self):
        self.cards();self.revise('edition',lambda r:data(r).update(seriesRecordIds=['ch1']),'declare-series');template=self.c.review_template(self.project,'edition',1);self.assertEqual(160,len(template['cards']));self.assertEqual([],template['assessments'])
        manifest=page('review','continuity-review-manifest',template,rtype='plan');self.store.append(self.project,[package('pending',[manifest])]);self.assertFalse(self.c.projection(self.project)['reviews'][0]['coverage']['ready'])
        bad=copy.deepcopy(manifest);data(bad)['cards'][0]['contractDigest']='x'*64
        with self.assertRaises(FoundryError):self.store.append(self.project,[package('bad-pin',[bad])])
        bad=copy.deepcopy(manifest);data(bad)['cards'].pop()
        with self.assertRaises(FoundryError):self.store.append(self.project,[package('159',[bad])])
        data(manifest)['macroSynthesis']='A synthetic test-only disposition fixture.'
        for pin in template['cards']:
            for scope in ['book','series']:
                data(manifest)['assessments'].append({'cardId':pin['cardId'],'scope':scope,'diagnosis':'Synthetic catalog fixture, not a real review.','priority':'deferred','recommendedAction':'Perform the actual review.','preserveNote':'Preserve source evidence.','successTest':'Prospective fixture assertion only.','disposition':'not-applicable','dispositionReason':'Test-only synthetic Card.','evidence':[],'applicability':'not-applicable','strength':'Test source binding is explicit.','concern':'This is not a real Card review.','counterevidence':[],'evidenceGap':'No real manuscript assay was performed.'})
        data(manifest)['status']='ready';ready_request=package('ready-review',[manifest]);ready_request['data']['package']['expectedRecordDigests']={'review':self.store.detail(self.project,'review')['record']['recordDigest']};self.store.append(self.project,[ready_request]);coverage=self.c.projection(self.project)['reviews'][0]['coverage']
        self.assertEqual(160,coverage['bookAssessed']);self.assertEqual(160,coverage['seriesAssessed']);self.assertTrue(coverage['ready'])
        stale=copy.deepcopy(manifest);data(stale)['chapterDigests']['ch1']='0'*64;records=self.store._fold(self.store.events(self.project))['records'];self.assertFalse(review_coverage(stale,records)['ready']);self.assertIn('review-stale-snapshot',{e['code'] for e in review_coverage(stale,records)['issues']})
        self.revise('traveler',lambda r:r.update(content='Changed characterization.'));self.assertFalse(self.c.projection(self.project)['reviews'][0]['coverage']['ready'])
    def test_rehearsal_does_not_block_legacy_completion_tracked_optin_does(self):
        self.assertIn('snapshotDigest',self.store.completion_template(self.project)['data']);self.revise('edition',lambda r:data(r).update(mode='tracked',completionGate=True))
        with self.assertRaisesRegex(FoundryError,'160-Card'):self.store.completion_template(self.project)
        self.revise('ch1',lambda r:r.update(content='Ordinary save.'),'ordinary');self.assertEqual([],self.store.projection(self.project)['completions'])
    def test_closed_routes_actor_cli_jsonl_and_readonly_validation(self):
        before=self.store.events(self.project);result=post_foundry(self.db,self.parts+['validate'],{}, {'records':[self.checkpoint()]},True);self.assertFalse(result['persisted']);self.assertEqual(before,self.store.events(self.project))
        with self.assertRaises(FoundryError):get_foundry(self.db,self.parts,{'path':['/etc/passwd']})
        with self.assertRaises(FoundryError):get_foundry(self.db,self.parts+['state'],{'editionId':['edition'],'characterId':['traveler'],'cut':['subjective'],'book':['1']})
        note=command('note-added','human-note',{'recordId':'traveler','body':'A human note.','supersedesEventId':None});post_foundry(self.db,self.parts,{}, {'commands':[note]},True);self.assertEqual(HUMAN,self.store.events(self.project)[-1]['actorId'])
        result=get_foundry(self.db,self.parts+['export'],{'format':['jsonl']});self.assertIsInstance(result,JsonlExport)
        output=io.StringIO()
        with redirect_stdout(output):code=main(['--db',str(self.path),'continuity-state','--project',self.project,'--edition','edition','--character','traveler'])
        self.assertEqual(0,code,output.getvalue());self.assertEqual(0,json.loads(output.getvalue())['state']['xp'])
        output=io.StringIO()
        with redirect_stdout(output):code=main(['--db',str(self.path),'continuity-export','--project',self.project,'--format','jsonl'])
        self.assertEqual(0,code,output.getvalue());self.assertEqual(2,len(output.getvalue().splitlines()))
    def test_blind_package_correction_rejected_and_exact_rebase_preserves_history(self):
        changed=copy.deepcopy(self.character);changed['content']='A changed wiki body.'
        request=package('blind',[changed]);before=self.store.events(self.project)
        with self.assertRaises(FoundryError):self.store.append(self.project,[request])
        self.assertEqual(before,self.store.events(self.project));request['data']['package']['expectedRecordDigests']={'traveler':self.store.detail(self.project,'traveler')['record']['recordDigest']}
        self.store.append(self.project,[request]);self.assertEqual(2,len(self.c.detail(self.project,'traveler')['history']));self.assertTrue(self.store.replay(self.project)['ok'])
    def test_selected_export_with_two_editions_and_reader_safe_explicit_revision(self):
        other=page('other-edition','continuity-edition',{'mode':'rehearsal','completionGate':False,'books':[{'book':1,'chapterIds':[]}]},rtype='plan')
        self.store.append(self.project,[package('other-edition',[other])])
        self.assertEqual(2,len(self.c.projection(self.project,'edition')['editions']))
        exported=self.c.export(self.project,'edition');self.assertNotIn('other-edition',[r['id'] for r in exported['records']])
        self.revise('traveler',lambda r:(r.update(content='Late truth.'),data(r).update(disclosedAt={'book':1,'chapter':2,'scene':1})))
        self.assertNotIn('Late truth',self.c.detail(self.project,'traveler',cut=(1,1,1))['record']['content'])
        self.assertEqual('Late truth.',self.c.detail(self.project,'traveler',cut=(1,2,1))['record']['content'])
    def test_export_uses_one_frozen_model_with_detail_parity(self):
        self.store.append(self.project,[package('export-events',[event('early',1,1),event('later',2,2)])])
        self.revise('traveler',lambda r:(r.update(content='Late disclosure.'),data(r).update(disclosedAt={'book':1,'chapter':2,'scene':1})))
        for cut,as_of in [(None,None),((1,1,1),None),(None,1)]:
            projection=self.c.projection(self.project,'edition',as_of,cut)
            expected=[self.c.detail(self.project,r['id'],'edition',as_of,cut)['record'] for group in ('editions','events','wiki','checkpoints','reviews') for r in projection[group] if r['id']!='other-edition']
            with patch.object(self.c,'model',wraps=self.c.model) as frozen:
                exported=self.c.export(self.project,'edition',as_of,cut)
            self.assertEqual(1,frozen.call_count);self.assertEqual(expected,exported['records'])
            lines=self.c.export(self.project,'edition',as_of,cut,format='jsonl').content.decode().splitlines()
            self.assertEqual(expected,[json.loads(line) for line in lines])
        original=self.c.model
        def save_after_snapshot(*args,**kwargs):
            model=original(*args,**kwargs)
            self.revise('traveler',lambda r:r.update(content='Concurrent new edit.'),'concurrent-export-edit')
            return model
        with patch.object(self.c,'model',side_effect=save_after_snapshot) as frozen:
            exported=self.c.export(self.project,'edition')
        self.assertEqual(1,frozen.call_count)
        self.assertEqual('Late disclosure.',next(r for r in exported['records'] if r['id']=='traveler')['content'])
        self.assertEqual('Concurrent new edit.',self.c.detail(self.project,'traveler')['record']['content'])
    def test_invalid_clock_and_negative_earned_state(self):
        bad=event('clock',1,1);data(bad)['coordinates']['localTime']['value']=float('inf')
        with self.assertRaises(ValueError):self.store.append(self.project,[package('bad-clock',[bad])])
        self.store.append(self.project,[package('negative',[event('negative',1,1,deltas=[delta(-10)])])]);result=self.c.state(self.project,'edition','traveler');self.assertEqual(0,result['state']['xp']);self.assertEqual('delta-range-conflict',result['conflicts'][0]['code'])

if __name__=='__main__':unittest.main()
