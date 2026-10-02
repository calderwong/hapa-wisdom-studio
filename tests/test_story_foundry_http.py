"""One ephemeral loopback server per test; sequential requests, no subprocesses.

Owner: this fixture. One serve thread plus at most one request thread. All
requests have five-second deadlines; finally shutdown, close and join own the
server. Temporary database cleanup is registered before server startup.
"""
import json
import threading
import unittest
import urllib.error
import urllib.request
from http.cookies import SimpleCookie

from hapa_wisdom_studio.server import WisdomHTTPServer, CSRF_COOKIE_NAME, CSRF_HEADER_NAME, SESSION_COOKIE_NAME
from hapa_wisdom_studio.story_foundry import HUMAN, command
import test_story_foundry as fixture


class FoundryHttpTests(unittest.TestCase):
    def setUp(self):
        self.baseline_threads = {t.ident for t in threading.enumerate()}
        fixture.FoundryTests.setUp(self)
        self.addCleanup(lambda: fixture.FoundryTests.tearDown(self))
        self.store.append(self.project,[fixture.package_request()])
        self.server=WisdomHTTPServer(('127.0.0.1',0),db_path=self.db_path,token='synthetic-foundry-test-only')
        self.addCleanup(self.server.server_close)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True,name='foundry-test-server')
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.base=f'http://127.0.0.1:{self.server.server_address[1]}'
        self.root=f'/v1/projects/{self.project}/story-foundry'

    def stop_server(self):
        self.server.shutdown();self.server.server_close();self.thread.join(3)
        self.assertFalse(self.thread.is_alive())
        self.assertFalse([t for t in threading.enumerate() if t.ident not in self.baseline_threads and t.is_alive()])

    def request(self,path,method='GET',body=None,headers=None):
        headers={'Authorization':'Bearer synthetic-foundry-test-only','Content-Type':'application/json'} if headers is None else headers
        req=urllib.request.Request(self.base+path,method=method,data=json.dumps(body).encode() if body is not None else None,headers=headers)
        try:
            with urllib.request.urlopen(req,timeout=5) as response:return response.status,json.loads(response.read()),response.headers
        except urllib.error.HTTPError as error:return error.code,json.loads(error.read()),error.headers

    def test_first_party_bootstrap_strict_session_and_answer_custody(self):
        status,_,response_headers=self.request('/session/first-party',headers={});self.assertEqual(405,status);self.assertIsNone(response_headers.get('Set-Cookie'))
        headers={'Origin':self.base,'Sec-Fetch-Site':'same-origin','X-Hapa-Intent':'first-party-session'}
        for name in list(headers):
            missing={k:v for k,v in headers.items() if k!=name}
            status,_,_=self.request('/session/first-party','POST',headers=missing);self.assertEqual(403,status,name)
        for changed in [{'Origin':'https://example.invalid'},{'Sec-Fetch-Site':'cross-site'},{'X-Hapa-Intent':'wrong'}]:
            status,_,_=self.request('/session/first-party','POST',headers={**headers,**changed});self.assertEqual(403,status)
        status,_,_=self.request('/session/first-party','POST',{},headers);self.assertEqual(403,status)
        status,_,_=self.request('/session/first-party?unexpected=1','POST',headers=headers);self.assertEqual(403,status)
        status,body,cookie_headers=self.request('/session/first-party','POST',headers=headers);self.assertEqual(200,status)
        self.assertEqual({'ok':True,'csrfHeader':CSRF_HEADER_NAME},body)
        cookies=SimpleCookie()
        for value in cookie_headers.get_all('Set-Cookie'):cookies.load(value)
        self.assertTrue(cookies[SESSION_COOKIE_NAME]['httponly']);self.assertEqual('Strict',cookies[SESSION_COOKIE_NAME]['samesite'])
        browser={**headers,'Cookie':'; '.join(f'{k}={v.value}' for k,v in cookies.items()),'Content-Type':'application/json',CSRF_HEADER_NAME:cookies[CSRF_COOKIE_NAME].value}
        question=self.store.detail(self.project,'q-1')['record']
        answer=command('answer-added','browser-answer',{'recordId':'q-1','body':'A synthetic answer.','questionRecordDigest':question['recordDigest'],'supersedesEventId':None})
        status,_,_=self.request(self.root,'POST',{'commands':[answer]});self.assertEqual(403,status)
        status,_,_=self.request(self.root,'POST',{'commands':[answer]},{k:v for k,v in browser.items() if k!=CSRF_HEADER_NAME});self.assertEqual(403,status)
        status,result,_=self.request(self.root,'POST',{'commands':[answer]},browser);self.assertEqual(200,status,result)
        self.assertEqual(HUMAN,self.store.events(self.project)[-1]['actorId'])
        status,result,_=self.request(self.root+'/replay');self.assertEqual(200,status);self.assertTrue(result['ok'])

    def test_auth_query_scope_and_ui_source_no_secret(self):
        status,_,_=self.request(self.root,headers={});self.assertEqual(401,status)
        status,projection,_=self.request(self.root);self.assertEqual(200,status)
        self.assertNotIn('content',projection['records'][0])
        for query in ['?unknown=true','?unknown=']:
            status,_,_=self.request(self.root+query);self.assertEqual(400,status)
        status,_,_=self.request(f'/v1/projects/{self.other}/story-foundry/records/blue');self.assertEqual(404,status)
        status,detail,_=self.request(self.root+'/records/blue');self.assertEqual(200,status);self.assertIn('bridge',detail['record']['content'])
        self.assertNotIn('synthetic-foundry-test-only',json.dumps(projection))
        status,_,_=self.request(self.root,'POST',{'commands':[],'actorId':HUMAN});self.assertEqual(400,status)


if __name__=='__main__':unittest.main()
