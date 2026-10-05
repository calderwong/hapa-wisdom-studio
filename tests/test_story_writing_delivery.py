"""Bounded synthetic owner/index handoff; live manuscripts are never fixtures.

Set HAPA_TEST_PROTOCOL_CATALOG to the existing owner CLI for the integration
case. Everything it writes is inside TemporaryDirectory, never the live DB.
"""
import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import unittest
import threading
from http.cookies import SimpleCookie
from unittest.mock import patch, Mock

from hapa_wisdom_studio.story_foundry import FoundryError, command, record, digest, text_digest
from hapa_wisdom_studio.story_continuity import record_digest
from hapa_wisdom_studio.story_writing_delivery import WritingDelivery, SCHEMA, ROLE, KIND
from hapa_wisdom_studio.story_continuity_surfaces import get_continuity
from test_story_writing import WritingTests
import test_story_foundry_http as http_fixture


class DeliveryTests(unittest.TestCase):
    setUp = WritingTests.setUp
    tearDown = WritingTests.tearDown
    current = WritingTests.current
    typed = WritingTests.typed
    optin = WritingTests.optin
    batch = WritingTests.batch

    def fixture(self, actual=False):
        root = Path(self.tmp.name).resolve(); source = root/'discovery'; source.mkdir(exist_ok=True)
        cli = Path(os.environ['HAPA_TEST_PROTOCOL_CATALOG']).resolve() if actual else root/'catalog.py'
        if not actual: cli.write_text('# pinned synthetic fixture; mocked child\n')
        dest = root/'second-brain.sqlite3'
        with sqlite3.connect(dest) as cx:
            cx.execute('CREATE TABLE IF NOT EXISTS wiki_articles(article_id TEXT PRIMARY KEY,slug TEXT UNIQUE,title TEXT,article_type TEXT,summary TEXT,body_md TEXT,related_json TEXT,created_at TEXT,updated_at TEXT)')
            cx.execute('CREATE VIRTUAL TABLE IF NOT EXISTS article_fts USING fts5(article_id UNINDEXED,title,summary,body_md)')
        config = root/'config.json'
        config.write_text(json.dumps({'schemaVersion':SCHEMA,'projectIds':[self.project],'cliPath':str(cli),
            'cliSha256':text_digest(cli.read_text()),'database':str(dest),'sourceRoot':str(source)}))
        self.delivery = WritingDelivery(self.db, config)
        return dest

    def intent(self):
        packet = self.w.packet(self.project,'edition','ch1')
        req = self.batch(); rows = req['data']['package']['records']; tx = rows[-1]
        old = self.current('traveler'); changed = record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')})
        changed['content'] = 'Synthetic opal sentinel discovered beside the blue door.'
        rows.insert(0,changed)
        req['data']['package']['expectedRecordDigests']['traveler']=record_digest(old)
        d=tx['fields']['writing']; d['inputPins']=packet['recordPins']; d['changes']={r['id']:record_digest(r) for r in rows if r['id']!='tx'}
        d['outbox']=[{'owner':'hapa-second-brain','recordIds':['traveler'],'status':'pending','idempotencyKey':'outbox'}]
        request={'transactionId':'tx','outboxId':'outbox','transactionDigest':record_digest(tx),'requestId':'delivery-1'}
        return {'commitId':'commit-1','basis':{'editionId':'edition','chapterId':'ch1','branchId':'draft-main','asOfSequence':packet['asOfSequence'],
                 'packetDigest':packet['packetDigest'],'recordIds':[],'readerCut':None},'commands':[req],'deliveries':[request]}

    def fake_catalog(self,*args,**kwargs): return {'ok':True,'fresh':True,'documents':[]}

    def test_source_commit_delivery_receipt_packet_and_exact_retry(self):
        self.fixture(); self.optin(); body=self.intent()
        with patch.object(self.delivery,'_catalog',side_effect=self.fake_catalog):
            result=self.delivery.commit(self.project,body); self.assertTrue(result['ok']); self.assertTrue(result['sourceCommitted'])
            self.assertEqual('delivered',result['deliveries'][0]['status'])
            retry=self.delivery.commit(self.project,body); self.assertEqual(2,retry['commit']['deduplicated'])
        current=self.w.packet(self.project,'edition','ch1')
        self.assertTrue(current['continuation']['allowed'],current['continuation'])
        self.assertEqual('Synthetic opal sentinel discovered beside the blue door.',next(r['content'] for r in current['records'] if r['id']=='traveler'))
        self.assertEqual(2,len(self.store.detail(self.project,'ch1')['history']))
        self.assertTrue(self.store.replay(self.project)['ok'])

    def test_destination_failure_does_not_rollback_source_and_blocks_packet(self):
        self.fixture(); body=self.intent()
        with patch.object(self.delivery,'_catalog',side_effect=FoundryError('fixture failure')):
            result=self.delivery.commit(self.project,body)
        self.assertTrue(result['sourceCommitted']); self.assertFalse(result['ok'])
        self.assertEqual('failed',result['deliveries'][0]['status'])
        self.assertEqual(body['commands'][0]['data']['package']['records'][1]['content'],self.current('ch1')['content'])
        packet=self.w.packet(self.project,'edition','ch1')
        self.assertIn('writing-delivery-incomplete',{b['code'] for b in packet['continuation']['blockers']})
        with patch.object(self.delivery,'_catalog',side_effect=self.fake_catalog):
            self.assertTrue(self.delivery.deliver(self.project,body['deliveries'][0])['ok'])

    def test_changed_request_and_source_rejected_and_forged_receipt_refused(self):
        self.fixture(); body=self.intent()
        with patch.object(self.delivery,'_catalog',side_effect=self.fake_catalog): result=self.delivery.commit(self.project,body)
        old=result['deliveries'][0]['receipt']; forged=record({k:old[k] for k in ('id','type','title','content','status','order','fields','links')})
        forged['fields']['delivery']['status']='pending'
        with self.assertRaisesRegex(FoundryError,'owner-service'):
            self.store.append(self.project,[command('record-revised','forge',{'record':forged,'expectedRecordDigest':record_digest(old),'reason':'Attempted forged receipt'})])
        chapter=self.current('traveler'); changed=record({k:chapter[k] for k in ('id','type','title','content','status','order','fields','links')}); changed['content']='Later source revision'
        self.store.append(self.project,[command('record-revised','drift',{'record':changed,'expectedRecordDigest':record_digest(chapter),'reason':'Synthetic drift'})])
        self.assertFalse(self.delivery.status(self.project,'tx','outbox')['sourceFresh'])
        with self.assertRaises(FoundryError):self.delivery.deliver(self.project,body['deliveries'][0])

    def test_basis_tail_mismatch_and_atomic_rejection(self):
        self.fixture(); body=self.intent(); before=self.current('ch1')['recordDigest']
        self.store.append(self.project,[command('note-added','concurrent',{'recordId':None,'body':'Concurrent writer note','supersedesEventId':None})])
        with self.assertRaisesRegex(FoundryError,'basis changed'):self.delivery.commit(self.project,body)
        self.assertEqual(before,self.current('ch1')['recordDigest'])
        body['basis']['packetDigest']='0'*64
        with self.assertRaisesRegex(FoundryError,'Packet digest'):self.delivery.commit(self.project,body)

    def test_scope_paths_prose_budget_and_semantic_review_rejected(self):
        self.fixture(); body=self.intent(); body['path']='/tmp/arbitrary'
        with self.assertRaises(FoundryError):self.delivery.commit(self.project,body)
        body.pop('path'); tx=body['commands'][0]['data']['package']['records'][-1];tx['fields']['writing']['outbox'][0]['recordIds']=['ch1']
        body['deliveries'][0]['transactionDigest']=record_digest(tx)
        with self.assertRaisesRegex(FoundryError,'non-chapter'):self.delivery.commit(self.project,body)
        with patch.dict(os.environ,{ROLE:'1'}):
            with self.assertRaisesRegex(FoundryError,'cannot orchestrate'):self.delivery.config(self.project)

    def test_missing_config_retains_failed_receipt_and_changed_identity_rejects(self):
        self.fixture();body=self.intent();self.delivery.config_path.unlink()
        result=self.delivery.commit(self.project,body)
        self.assertTrue(result['sourceCommitted']);self.assertFalse(result['ok'])
        changed=copy.deepcopy(body);changed['commitId']='other-commit'
        with self.assertRaises(FoundryError):self.delivery.commit(self.project,changed)
        self.assertEqual('failed',self.delivery.status(self.project,'tx','outbox')['status'])

    def test_manifest_tampering_is_visible_and_never_claims_freshness(self):
        self.fixture();body=self.intent()
        with patch.object(self.delivery,'_catalog',side_effect=self.fake_catalog):self.delivery.commit(self.project,body)
        manifest=next((Path(self.tmp.name)/'discovery').glob('manifest-*.json'))
        manifest.write_text('{}');before=self.store.events(self.project)
        with patch.object(self.delivery,'_catalog') as child:
            status=self.delivery.status(self.project,'tx','outbox',True)
            self.assertFalse(status['destinationFresh']);child.assert_not_called()
        self.assertEqual(before,self.store.events(self.project))

    def test_http_session_csrf_commit_status_and_owner_actor(self):
        from hapa_wisdom_studio.server import WisdomHTTPServer, CSRF_COOKIE_NAME, CSRF_HEADER_NAME
        self.fixture();body=self.intent()
        server=WisdomHTTPServer(('127.0.0.1',0),db_path=self.db.path,token='synthetic-foundry-test-only')
        thread=threading.Thread(target=server.serve_forever,daemon=True,name='writing-delivery-http-fixture')
        thread.start();self.base=f'http://127.0.0.1:{server.server_address[1]}'
        route=f'/v1/projects/{self.project}/story-foundry/continuity'
        call=lambda *args,**kw:http_fixture.FoundryHttpTests.request(self,*args,**kw)
        try:
            self.assertEqual(401,call(route+'/writing-commit','POST',body,headers={})[0])
            bootstrap={'Origin':self.base,'Sec-Fetch-Site':'same-origin','X-Hapa-Intent':'first-party-session'}
            status,_,headers=call('/session/first-party','POST',headers=bootstrap);self.assertEqual(200,status)
            cookies=SimpleCookie()
            for value in headers.get_all('Set-Cookie'):cookies.load(value)
            browser={**bootstrap,'Cookie':'; '.join(f'{k}={v.value}' for k,v in cookies.items()),'Content-Type':'application/json'}
            before=self.store.events(self.project)
            self.assertEqual(403,call(route+'/writing-commit','POST',body,browser)[0]);self.assertEqual(before,self.store.events(self.project))
            browser[CSRF_HEADER_NAME]=cookies[CSRF_COOKIE_NAME].value
            with patch('hapa_wisdom_studio.story_writing_delivery.CONFIG',self.delivery.config_path),patch.object(WritingDelivery,'_catalog',side_effect=self.fake_catalog):
                status,result,_=call(route+'/writing-commit','POST',body,browser)
                self.assertEqual(200,status,result);self.assertTrue(result['sourceCommitted']);self.assertTrue(result['ok'])
                status,receipt,_=call(route+'/writing-delivery?transactionId=tx&outboxId=outbox');self.assertEqual(200,status,receipt)
                self.assertEqual('delivered',receipt['status']);self.assertIsNone(receipt['destinationFresh'])
                self.assertEqual(400,call(route+'/writing-delivery?transactionId=tx&outboxId=outbox&path=/tmp')[0])
            actors={e['actorId'] for e in self.store.events(self.project)[1:]}
            self.assertEqual({'requester:writer-integration','service:writing-discovery'},actors)
        finally:
            server.shutdown();server.server_close();thread.join(3);self.assertFalse(thread.is_alive())

    def test_exact_child_arguments_environment_and_timeout_cleanup(self):
        self.fixture(); config=self.delivery.config(self.project)
        child=Mock(); child.communicate.side_effect=[subprocess.TimeoutExpired('catalog',30),(b'',b'')];child.poll.return_value=None
        with patch('subprocess.Popen',return_value=child) as spawn:
            with self.assertRaisesRegex(FoundryError,'timed out'):self.delivery._catalog(config,Path(self.tmp.name)/'manifest.json')
        args,kwargs=spawn.call_args
        self.assertEqual(['-I','-B',config['cliPath']],args[0][1:4]); self.assertFalse(kwargs['shell'])
        self.assertEqual({ROLE:'1','LANG':'en_US.UTF-8'},kwargs['env']);child.terminate.assert_called_once()
        self.assertEqual(2,child.communicate.call_count)

    @unittest.skipUnless(os.environ.get('HAPA_TEST_PROTOCOL_CATALOG'),'Existing Second Brain owner CLI is not supplied')
    def test_real_owner_index_query_history_retry_stale_readback(self):
        dest=self.fixture(actual=True); self.optin(); body=self.intent()
        result=self.delivery.commit(self.project,body); self.assertTrue(result['ok'],result)
        status=self.delivery.status(self.project,'tx','outbox',True);self.assertTrue(status['destinationFresh'],status)
        with sqlite3.connect(dest) as cx:
            self.assertEqual(1,cx.execute("SELECT count(*) FROM article_fts WHERE article_fts MATCH 'opal'").fetchone()[0])
            initial=cx.execute('SELECT count(*) FROM protocol_document_revisions').fetchone()[0]
        self.delivery.commit(self.project,body)
        with sqlite3.connect(dest) as cx:
            self.assertEqual(initial,cx.execute('SELECT count(*) FROM protocol_document_revisions').fetchone()[0])
            cx.execute('DELETE FROM article_fts')
        before=self.store.events(self.project)
        self.assertFalse(self.delivery.status(self.project,'tx','outbox',True)['destinationFresh'])
        self.assertEqual(before,self.store.events(self.project))
        self.assertTrue(self.delivery.deliver(self.project,body['deliveries'][0])['ok'])
        self.assertTrue(self.delivery.status(self.project,'tx','outbox',True)['destinationFresh'])


del WritingTests
if __name__=='__main__': unittest.main()
