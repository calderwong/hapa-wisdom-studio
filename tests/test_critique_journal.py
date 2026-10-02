from __future__ import annotations

import copy
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio.critique_cli import event_id, main, pin_requests, prepare_import
from hapa_wisdom_studio.critique_journal import CritiqueJournal, CritiqueJournalError, HUMAN, command, digest, text_digest
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.story import StoryStudio


class CritiqueJournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / 'studio.sqlite3'
        self.db = Database(self.db_path)
        self.project = StoryStudio(self.db).create_project('Journal fixture')['id']
        self.other = StoryStudio(self.db).create_project('Other scope')['id']
        self.cards = []
        with self.db.transaction() as cx:
            for number in [1,2]:
                card_id = f'NAR-{number:03}'
                card = {'cardId':card_id,'name':f'Fixture {number}','deck':'Narrative',
                        'revision':{'revisionId':f'cardrev-fixture-{number}','number':4},
                        'provenance':{'sourceDigest':str(number)*64},
                        'outputContract':{'contractDigest':'b'*64,'contractVersion':'0.2'}}
                self.cards.append(card)
                cx.execute('INSERT INTO cards(id,name,deck,current_revision_id,source_digest,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',
                           (card_id,card['name'],card['deck'],card['revision']['revisionId'],str(number)*64,utc_now(),utc_now()))
                cx.execute('INSERT INTO card_revisions(id,card_id,revision_number,payload_json,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?)',
                           (card['revision']['revisionId'],card_id,4,json_dump(card),'fixture','system:fixture',utc_now()))
        self.store = CritiqueJournal(self.db)
        self.baseline = 'A baseline passage.\nA second line.\n'
        self.pins = pin_requests(self.cards,self.baseline,'r0004','MANUSCRIPT.md')
        self.store.append_batch(self.project,self.pins)
        self.catalog_id, self.manuscript_id = [event_id(self.project,p['idempotencyKey']) for p in self.pins]

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def finding(self, card=0):
        source = self.cards[card]
        record = {'card_id':source['cardId'],'card_revision':source['revision'],
                  'source_output_contract':source['outputContract'],
                  'outputs':{'Diagnosis':'The fixture lacks a consequence.','priority score':50,
                             'one recommended action':'Add an evidenced consequence.','preserve note':'Preserve the baseline constraint.',
                             'success test':{'status':'prospective','specific_test':'Compare exact baseline and revision.'}},
                  'framework':{'quality_score':2,'applicability_score':2,'impact_score':5,'confidence':1,'priority_score':50,
                               'evidence':[{'exact_excerpt':'A baseline passage.'}],'uncertainty':['No candidate evaluated.']}}
        data = {'cardId':source['cardId'],'cardRevisionId':source['revision']['revisionId'],
                'cardSourceDigest':source['provenance']['sourceDigest'],'cardSnapshotDigest':digest(source),
                'outputContractDigest':source['outputContract']['contractDigest'],'catalogEventId':self.catalog_id,
                'manuscriptEventId':self.manuscript_id,'manuscriptSha256':text_digest(self.baseline),
                'assessmentId':'assessment-fixture-'+str(card),'runId':'run-fixture',
                'reportedActor':{'label':'Machine fixture','type':'external-assessment','verification':'reported-not-runtime-verified'},
                'source':{'name':'fixture.json','sha256':'c'*64,'recordDigest':digest(record),'wrapper':{'family':'NAR'}},
                'outputs':record['outputs'],'vector':record['framework'],'publicRecord':record,
                'supersedesEventId':None,'responseEventIds':[],'revisionEventId':None}
        return command('assessment-imported', 'finding-'+str(card), data)

    def add_finding(self):
        return self.store.append_batch(self.project,[self.finding()])['eventIds'][0]

    def response(self,finding,key='response-fixture'):
        return command('response-added',key,{'findingEventId':finding,'summary':'The documented incident can supply this consequence.',
                      'rationale':'Use an existing attributed source; do not invent biography.','supersedesEventId':None})

    def test_append_only_dedupe_and_source_immutability(self):
        before = self.db.all('SELECT * FROM card_revisions')
        request=self.finding(); first=self.store.append_batch(self.project,[request]); second=self.store.append_batch(self.project,[request])
        self.assertEqual(first['eventIds'],second['eventIds']);self.assertEqual(0,second['appended'])
        changed=copy.deepcopy(request);changed['data']['outputs']['Diagnosis']='Different judgment'
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[changed])
        for sql in ['UPDATE critique_journal_events SET created_at="changed"','DELETE FROM critique_journal_events']:
            with self.assertRaises(sqlite3.IntegrityError):self.db.connection.execute(sql)
            self.db.connection.rollback()
        self.assertEqual(before,self.db.all('SELECT * FROM card_revisions'))
        self.assertEqual(1,self.store.projection(self.project)['summary']['missingAssessments'])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_full_source_packet_requires_exact_record_and_manuscript_and_retries_atomically(self):
        prior=self.add_finding();content=self.baseline+'New candidate.\n'
        pin=pin_requests(self.cards,content,'r0006','candidate.md')[1]
        self.store.append_batch(self.project,[pin]);pin_id=event_id(self.project,pin['idempotencyKey'])
        request=self.finding();request['idempotencyKey']='packet-assessment'
        data=request['data'];data.update(manuscriptEventId=pin_id,manuscriptSha256=text_digest(content))
        raw=json.dumps({'cards':[data['publicRecord']],'publicAudit':'Exact public rationale.'},ensure_ascii=False,indent=2)
        packet=command('source-document-pinned','packet-source',{'manuscriptEventId':pin_id,'manuscriptSha256':text_digest(content),
            'documentRole':'critique-packet','sourceLabel':'Fixture complete packet','content':raw,'sha256':text_digest(raw)})
        data['source'].update(sha256=text_digest(raw),wrapper={'assessmentPhase':'independent-new-candidate',
            'packetEventId':event_id(self.project,packet['idempotencyKey']),'priorReviewEventIds':[prior]})
        result=self.store.append_batch(self.project,[packet,request]);self.assertEqual(2,result['appended'])
        self.assertEqual(2,self.store.append_batch(self.project,[packet,request])['deduplicated'])
        self.assertEqual(raw,self.store.get(self.project,result['eventIds'][0])['data']['content'])
        bad=copy.deepcopy(request);bad['idempotencyKey']='invalid-packet-record'
        bad['data']['publicRecord']['newField']='Absent from original source packet'
        bad['data']['source']['recordDigest']=digest(bad['data']['publicRecord'])
        before=len(self.store.events(self.project))
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[bad])
        self.assertEqual(before,len(self.store.events(self.project)))
        bad=copy.deepcopy(request);bad['idempotencyKey']='invalid-prior-scope'
        bad['data']['source']['wrapper']['priorReviewEventIds']=[result['eventIds'][1]]
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[bad])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_transaction_rollback_and_restart_recovery(self):
        finding=self.add_finding();response=self.response(finding);bad=copy.deepcopy(response);bad['idempotencyKey']='bad';bad['data']['findingEventId']='missing'
        before=len(self.store.events(self.project))
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[response,bad])
        self.assertEqual(before,len(self.store.events(self.project)))
        self.db.close();self.db=Database(self.db_path);self.store=CritiqueJournal(self.db)
        self.assertEqual(1,self.store.append_batch(self.project,[response])['appended'])
        self.assertEqual(1,self.store.append_batch(self.project,[response])['deduplicated'])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_manual_decision_distinct_and_atomic(self):
        finding=self.add_finding();response=self.response(finding)
        decision=command('decision-recorded','decision-fixture',{**response['data'],'decision':'defer','responseEventId':event_id(self.project,response['idempotencyKey'])})
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[response,decision])
        self.assertEqual(0,self.store.projection(self.project)['summary']['responses'])
        self.store.append_batch(self.project,[response,decision],actor=HUMAN)
        self.assertEqual('defer',self.store.projection(self.project)['items'][0]['status'])
        self.assertEqual(1,self.store.projection(self.project)['summary']['humanDecisions'])
        self.assertEqual(HUMAN,self.store.events(self.project)[-1]['actorId'])

    def test_revision_reassessment_and_correction_preserve_original(self):
        finding=self.add_finding();response=self.response(finding);self.store.append_batch(self.project,[response])
        response_id=event_id(self.project,response['idempotencyKey'])
        revised='A baseline passage with an evidenced consequence.\nA second line.\n'
        pin=pin_requests(self.cards,revised,'r0005','MANUSCRIPT.md')[1];pin_id=event_id(self.project,pin['idempotencyKey'])
        self.store.append_batch(self.project,[pin])
        revision=command('revision-linked','revision-fixture',{'manuscriptEventId':pin_id,'baselineManuscriptEventId':self.manuscript_id,
                         'findingEventIds':[finding],'responseEventIds':[response_id],'summary':'Evidence added.','rationale':'Responds to the original diagnosis.',
                         'passages':[{'label':'Opening','beforeStart':0,'beforeEnd':19,'afterStart':0,'afterEnd':49}]})
        self.store.append_batch(self.project,[revision])
        reassess=self.finding();reassess['kind']='reassessment-imported';reassess['idempotencyKey']='reassessment-fixture'
        reassess['data'].update(manuscriptEventId=pin_id,manuscriptSha256=text_digest(revised),supersedesEventId=finding,
                              responseEventIds=[response_id],revisionEventId=event_id(self.project,revision['idempotencyKey']))
        self.store.append_batch(self.project,[reassess])
        corrected=copy.deepcopy(self.finding());corrected['kind']='assessment-corrected';corrected['idempotencyKey']='correction-fixture'
        corrected['data']['supersedesEventId']=finding
        self.store.append_batch(self.project,[corrected])
        detail=self.store.card_detail(self.project,'NAR-001')
        self.assertEqual(3,len([e for e in detail['history'] if e['kind'].startswith('assessment') or e['kind']=='reassessment-imported']))
        self.assertIn('evidenced consequence',detail['diffs'][0]['diff'])
        self.assertEqual('The fixture lacks a consequence.',self.store.get(self.project,finding)['data']['outputs']['Diagnosis'])
        self.assertTrue(self.store.replay(self.project)['ok'])
        self.assertEqual(0,self.db.one('SELECT COUNT(*) AS n FROM manuscript_versions')['n'])

    def test_cross_project_binding_and_hidden_reasoning_rejected(self):
        finding=self.add_finding()
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.other,[self.response(finding)])
        with self.assertRaises(CritiqueJournalError):self.store.get(self.other,finding)
        bad=self.response(finding);bad['data']['scratchpad']='private'
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[bad])
        bad=self.finding();bad['data']['manuscriptSha256']='d'*64
        with self.assertRaises(CritiqueJournalError):self.store.append_batch(self.project,[bad])

    def test_finalized_import_exact_coverage_and_dry_run(self):
        wrapper={'family':'NAR','manuscript':{'sha256':text_digest(self.baseline)},'records':[self.finding(i)['data']['publicRecord'] for i in [0,1]]}
        path=Path(self.temp.name)/'NAR.json';path.write_text(json.dumps(wrapper))
        requests=prepare_import(self.store,self.project,path,'initial-fixture','External fixture','NAR')
        self.assertEqual(digest({k:v for k,v in wrapper.items() if k!='records'}),requests[0]['data']['source']['wrapper']['sourceWrapperDigest'])
        self.assertEqual(2,len(requests));before=len(self.store.events(self.project))
        output=io.StringIO()
        with redirect_stdout(output):code=main(['--db',str(self.db_path),'--dry-run','import','--project',self.project,'--file',str(path),'--family','NAR','--run','initial-fixture','--actor-label','External fixture','--finalized'])
        self.assertEqual(0,code,output.getvalue());self.assertEqual(before,len(self.store.events(self.project)))
        self.store.append_batch(self.project,requests)
        self.assertEqual(2,self.store.projection(self.project)['summary']['assessedCards'])
        wrapper['records'].pop();path.write_text(json.dumps(wrapper))
        with self.assertRaises(CritiqueJournalError):prepare_import(self.store,self.project,path,'initial-fixture','External fixture','NAR')

    def test_historical_card_snapshot_survives_new_catalog_pin(self):
        finding = self.add_finding()
        revised = copy.deepcopy(self.cards)
        revised[0]['name'] = 'Later source-owned fixture'
        revised[0]['revision'] = {'revisionId':'cardrev-fixture-later','number':5}
        with self.db.transaction() as cx:
            cx.execute('INSERT INTO card_revisions(id,card_id,revision_number,payload_json,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?)',
                       (revised[0]['revision']['revisionId'],revised[0]['cardId'],5,json_dump(revised[0]),'source fixture','system:fixture',utc_now()))
        self.store.append_batch(self.project,[pin_requests(revised,self.baseline,'r0004','MANUSCRIPT.md')[0]])
        detail = self.store.card_detail(self.project,'NAR-001')
        self.assertEqual('Later source-owned fixture',detail['cardSnapshot']['name'])
        historical = next(s for s in detail['cardSnapshots'] if s['catalogEventId']==self.store.get(self.project,finding)['data']['catalogEventId'])
        self.assertEqual(self.cards[0],historical['cardSnapshot'])
        self.assertEqual(digest(self.cards[0]),historical['cardSnapshotDigest'])
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_replay_reports_corrupted_and_malformed_fixture_payload(self):
        finding = self.add_finding()
        # Explicitly simulate storage damage in this disposable fixture only.
        self.db.connection.execute('DROP TRIGGER critique_journal_no_update')
        for payload in ['{}','not-json']:
            self.db.connection.execute('UPDATE critique_journal_events SET payload_json=? WHERE id=?',(payload,finding))
            self.db.connection.commit()
            result = self.store.replay(self.project)
            self.assertFalse(result['ok'])
            self.assertEqual([finding],result['failures'])


if __name__=='__main__':unittest.main()
