from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request
from http.cookies import SimpleCookie

from hapa_wisdom_studio.critique_cli import event_id
from hapa_wisdom_studio.critique_journal import HUMAN, command
from hapa_wisdom_studio.server import WisdomHTTPServer, CSRF_COOKIE_NAME, CSRF_HEADER_NAME
import test_critique_journal as fixture


class CritiqueJournalSurfaceTests(unittest.TestCase):
    setUpFixture = fixture.CritiqueJournalTests.setUp
    finding = fixture.CritiqueJournalTests.finding
    add_finding = fixture.CritiqueJournalTests.add_finding
    response = fixture.CritiqueJournalTests.response

    def setUp(self):
        self.setUpFixture()
        self.finding_id = self.add_finding()
        self.server = WisdomHTTPServer(('127.0.0.1',0),db_path=self.db_path,token='critique-fixture-only')
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'
        self.root = f'/v1/projects/{self.project}/critique-journal'

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join(3)
        fixture.CritiqueJournalTests.tearDown(self)

    def request(self,path,method='GET',body=None,headers=None):
        default={'Authorization':'Bearer critique-fixture-only','Content-Type':'application/json'}
        req=urllib.request.Request(self.base+path,data=json.dumps(body).encode() if body is not None else None,method=method,headers=default if headers is None else headers)
        try:
            with urllib.request.urlopen(req,timeout=5) as response:return response.status,json.loads(response.read()),response.headers
        except urllib.error.HTTPError as error:return error.code,json.loads(error.read()),error.headers

    def test_auth_scope_and_exact_commands(self):
        status,_,_=self.request(self.root,headers={});self.assertEqual(401,status)
        status,result,_=self.request(self.root);self.assertEqual(200,status);self.assertEqual(2,result['summary']['pinnedCards'])
        status,_,_=self.request(f'/v1/projects/{self.other}/critique-journal/events/{self.finding_id}');self.assertEqual(404,status)
        status,result,_=self.request(self.root+'?unknown=true');self.assertEqual(400,status)
        status,result,_=self.request(self.root,'POST',{'commands':[self.response(self.finding_id)],'actorId':HUMAN});self.assertEqual(400,status)
        status,result,_=self.request(self.root,'POST',{'commands':[self.response(self.finding_id)]});self.assertEqual(200,status)
        saved=self.store.get(self.project,result['eventIds'][0]);self.assertEqual('requester:authenticated-api',saved['actorId'])

    def test_session_manual_response_and_decision_persist_on_replay(self):
        status,_,headers=self.request('/session',headers={});self.assertEqual(200,status)
        cookies=SimpleCookie()
        for cookie in headers.get_all('Set-Cookie'):cookies.load(cookie)
        human_headers={'Cookie':'; '.join(f'{name}={value.value}' for name,value in cookies.items()),'Content-Type':'application/json',
                       'Origin':self.base,CSRF_HEADER_NAME:cookies[CSRF_COOKIE_NAME].value,'Sec-Fetch-Site':'same-origin'}
        response=self.response(self.finding_id,'ui-response')
        decision=command('decision-recorded','ui-decision',{**response['data'],'decision':'reject','responseEventId':event_id(self.project,'ui-response')})
        status,_,_=self.request(self.root,'POST',{'commands':[response,decision]});self.assertEqual(403,status)
        status,result,_=self.request(self.root,'POST',{'commands':[response,decision]},human_headers);self.assertEqual(200,status)
        self.assertEqual(2,result['appended'])
        status,result,_=self.request(self.root,'POST',{'commands':[response,decision]},human_headers);self.assertEqual(2,result['deduplicated'])
        status,detail,_=self.request(self.root+'/cards/NAR-001');self.assertEqual(200,status)
        self.assertEqual(HUMAN,detail['history'][-1]['actorId']);self.assertEqual('reject',detail['history'][-1]['data']['decision'])
        status,result,_=self.request(self.root+'/replay');self.assertTrue(result['ok'])
        missing_csrf={k:v for k,v in human_headers.items() if k!=CSRF_HEADER_NAME}
        status,_,_=self.request(self.root,'POST',{'commands':[self.response(self.finding_id,'csrf-blocked')]},missing_csrf);self.assertEqual(403,status)

    def test_reader_routes_authenticate_and_return_the_exact_pinned_text(self):
        status,_,_=self.request(self.root+'/reader',headers={});self.assertEqual(401,status)
        status,manifest,_=self.request(self.root+'/reader');self.assertEqual(200,status)
        pin=manifest['selectedManuscriptEventId'];chapter=manifest['chapters'][0]['id']
        status,body,_=self.request(self.root+f'/reader/{pin}/chapters/{chapter}');self.assertEqual(200,status)
        self.assertEqual(self.baseline,body['text'])
        self.assertEqual(self.finding_id,body['annotations'][0]['findingEventId'])
        status,_,_=self.request(self.root+'/reader/comparisons/'+self.finding_id,headers={});self.assertEqual(401,status)
        status,comparison,_=self.request(self.root+'/reader/comparisons/'+self.finding_id);self.assertEqual(200,status)
        self.assertEqual('A baseline passage.',comparison['originalEvidence'][0]['originalLocation']['quote'])
        status,compared,_=self.request(self.root+f'/reader/{pin}/comparisons/{self.finding_id}');self.assertEqual(200,status)
        self.assertEqual(pin,compared['current']['manuscriptEventId'])
        status,_,_=self.request(f'/v1/projects/{self.other}/critique-journal/reader/comparisons/{self.finding_id}');self.assertEqual(404,status)
        status,_,_=self.request(self.root+'/reader/comparisons/'+self.finding_id+'?unknown=true');self.assertEqual(400,status)
        status,_,_=self.request(f'/v1/projects/{self.other}/critique-journal/reader/{pin}');self.assertEqual(404,status)
        status,_,_=self.request(self.root+'/reader?unknown=true');self.assertEqual(400,status)


if __name__=='__main__':unittest.main()
