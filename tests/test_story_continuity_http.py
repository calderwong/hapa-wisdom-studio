"""One bounded ephemeral loopback server; no processes or background services."""
import json
import urllib.request
import unittest
from http.cookies import SimpleCookie
from hapa_wisdom_studio.server import CSRF_COOKIE_NAME, CSRF_HEADER_NAME
from hapa_wisdom_studio.story_foundry import command, HUMAN
import test_story_foundry_http as http_fixture
import test_story_continuity as fixture


class ContinuityHttpTests(unittest.TestCase):
    setUp = http_fixture.FoundryHttpTests.setUp
    stop_server = http_fixture.FoundryHttpTests.stop_server
    request = http_fixture.FoundryHttpTests.request

    def seed(self):
        edition=fixture.page('edition','continuity-edition',{'mode':'rehearsal','completionGate':False,'books':[{'book':1,'chapterIds':['ch-1','ch-2']}]},rtype='plan')
        self.store.append(self.project,[fixture.package('typed',[edition,fixture.wiki()])])

    def test_auth_closed_reads_jsonl_and_no_write_side_effect(self):
        self.seed();path=self.root+'/continuity';before=self.store.events(self.project)
        self.assertEqual(401,self.request(path,headers={})[0]);status,body,_=self.request(path);self.assertEqual(200,status,body);self.assertEqual(1,len(body['wiki']))
        status,state,_=self.request(path+'/state?editionId=edition&characterId=traveler&cut=subjective&sequence=0');self.assertEqual(200,status,state);self.assertIsNone(state['state']['xp'])
        self.assertEqual(400,self.request(path+'?unexpected=1')[0]);self.assertEqual(404,self.request(path+'/records/not-in-project')[0])
        req=urllib.request.Request(self.base+path+'/export?editionId=edition&format=jsonl',headers={'Authorization':'Bearer synthetic-foundry-test-only'})
        with urllib.request.urlopen(req,timeout=5) as response:
            self.assertEqual('application/x-ndjson',response.headers.get_content_type());raw=response.read().decode();self.assertIn('no-store',response.headers['Cache-Control']);self.assertIn('attachment',response.headers['Content-Disposition'])
        self.assertEqual(2,len([json.loads(line) for line in raw.splitlines()]));self.assertEqual(before,self.store.events(self.project))

    def test_writing_packet_authenticated_closed_and_readonly(self):
        self.seed();path=self.root+'/continuity/writing-packet?editionId=edition&chapterId=ch-1';before=self.store.events(self.project)
        self.assertEqual(401,self.request(path,headers={})[0])
        status,packet,_=self.request(path);self.assertEqual(200,status,packet)
        self.assertEqual('author-only-not-a-character-packet',packet['perspective']);self.assertFalse(packet['coverage']['truncated'])
        self.assertEqual(400,self.request(path+'&unexpected=yes')[0]);self.assertEqual(before,self.store.events(self.project))

    def test_browser_csrf_and_derived_actor_on_same_owner_writer(self):
        self.seed();path=self.root+'/continuity'
        first={'Origin':self.base,'Sec-Fetch-Site':'same-origin','X-Hapa-Intent':'first-party-session'}
        status,_,headers=self.request('/session/first-party','POST',headers=first);self.assertEqual(200,status)
        cookies=SimpleCookie()
        for value in headers.get_all('Set-Cookie'):cookies.load(value)
        browser={**first,'Cookie':'; '.join(f'{k}={v.value}' for k,v in cookies.items()),'Content-Type':'application/json'}
        body={'commands':[command('note-added','human-continuity-note',{'recordId':'traveler','body':'An authored note.','supersedesEventId':None})]}
        self.assertEqual(403,self.request(path,'POST',body,browser)[0]);status,result,_=self.request(path,'POST',body,{**browser,CSRF_HEADER_NAME:cookies[CSRF_COOKIE_NAME].value});self.assertEqual(200,status,result)
        self.assertEqual(HUMAN,self.store.events(self.project)[-1]['actorId'])
        status,result,_=self.request(path+'/validate','POST',{'records':[]});self.assertEqual(200,status,result);self.assertFalse(result['persisted'])
        self.assertEqual(400,self.request(path,'POST',{**body,'actorId':HUMAN})[0])

if __name__=='__main__':unittest.main()
