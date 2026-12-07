"""HTTP integration tests for authenticated private remote hosting."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

_import_data=tempfile.TemporaryDirectory()
with patch.object(sys,'argv',['server.py','--data',_import_data.name,'--no-browser']):
    import server

class RemoteServerTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.data=Path(tmp.name)
        for d in ('pdf','captures','logs'): (self.data/d).mkdir()
        self.token=server.load_token(self.data)
        self.http=server.ThreadingHTTPServer(('127.0.0.1',0),server.Handler)
        self.port=self.http.server_port
        self.origin=f'http://127.0.0.1:{self.port}'
        for target,name,value in [(server,'DATA',self.data),(server,'TOKEN',self.token),
                                  (server.args,'port',self.port),(server.args,'host','127.0.0.1'),
                                  (server.args,'public_origin',['https://device.example.ts.net:8443'])]:
            p=patch.object(target,name,value); p.start(); self.addCleanup(p.stop)
        thread=threading.Thread(target=self.http.serve_forever,daemon=True); thread.start()
        self.addCleanup(self.http.server_close); self.addCleanup(self.http.shutdown)

    def request(self,method,path,body=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
        try:
            conn.request(method,path,body,headers or {})
            r=conn.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally: conn.close()

    def login(self,origin=None):
        status,headers,_=self.request('POST','/login',urlencode({'token':self.token}),
            {'Content-Type':'application/x-www-form-urlencoded','Origin':origin or self.origin})
        self.assertEqual(status,303)
        self.assertIn('HttpOnly',headers['Set-Cookie'])
        self.assertIn('SameSite=Strict',headers['Set-Cookie'])
        if origin and origin.startswith('https:'): self.assertIn('Secure',headers['Set-Cookie'])
        cookie=headers['Set-Cookie'].split(';')[0]
        value=cookie.split('=',1)[1]
        return {'Cookie':cookie,'Origin':origin or self.origin,'X-Local-Token':server.csrf_token(value)}

    def test_authentication_and_private_reads(self):
        self.assertEqual(server.load_token(self.data),self.token)
        status,_,html=self.request('GET','/')
        self.assertEqual(status,200)
        self.assertIn(b'/login',html); self.assertNotIn(self.token.encode(),html)
        for path in ('/state','/backup','/original?id='+'a'*64,'/render?id='+'a'*64,'/logs?session=abc','/capture?id='+'a'*64):
            self.assertEqual(self.request('GET',path)[0],401,path)
        headers=self.login()
        status,_,html=self.request('GET','/',headers=headers)
        self.assertEqual(status,200); self.assertNotIn(self.token.encode(),html)
        self.assertIn(headers['X-Local-Token'].encode(),html)
        self.assertEqual(self.request('GET','/state',headers=headers)[0],200)
        self.assertEqual(self.request('GET','/backup',headers=headers)[0],200)
        self.assertEqual(self.request('GET','/state',headers={'Authorization':'Bearer '+self.token})[0],200)

    def test_csrf_and_stale_writes(self):
        a=self.login(); b=self.login()
        for h in (a,b):
            h['Content-Type']='application/json'; h['X-State-Revision']='empty'
        raw=json.dumps({'docs':[{'id':'a','html':'first'}]})
        self.assertEqual(self.request('POST','/state',raw,{**a,'X-Local-Token':'bad'})[0],401)
        self.assertEqual(self.request('POST','/state',raw,{**a,'Origin':'https://evil.invalid'})[0],401)
        self.assertEqual(self.request('POST','/state',raw,a)[0],200)
        self.assertEqual(self.request('POST','/state',json.dumps({'docs':[{'id':'b'}]}),b)[0],409)
        self.assertEqual(json.loads((self.data/'notes.json').read_text())['docs'][0]['id'],'a')

    def test_https_proxy_and_host_guard(self):
        headers=self.login('https://device.example.ts.net:8443')
        self.assertEqual(self.request('GET','/state',headers=headers)[0],200)
        self.assertEqual(self.request('GET','/state',headers={**headers,'Host':'evil.invalid'})[0],401)
        self.assertEqual(self.request('POST','/login',urlencode({'token':self.token}),{'Origin':'https://evil.invalid'})[0],401)
        self.assertEqual(self.request('POST','/logout',headers=headers)[0],303)

    def test_idempotent_state_retry_and_automatic_backup(self):
        h=self.login(); h.update({'Content-Type':'application/json','X-State-Revision':'empty'})
        raw=json.dumps({'docs':[{'id':'a','html':'first'}]})
        self.assertEqual(self.request('POST','/state',raw,h)[0],200)
        self.assertEqual(self.request('POST','/state',raw,h)[0],200)
        target=server.automatic_backup()
        self.assertTrue(target.is_file())
        self.assertEqual(server.automatic_backup(),target)
        import zipfile
        with zipfile.ZipFile(target) as z:
            self.assertEqual(z.namelist(),['notes.json'])
            self.assertEqual(z.read('notes.json').decode(),raw)
        result=json.loads(self.request('GET','/health',headers={**h,'X-Client-ID':'test-tab'})[2])
        self.assertGreaterEqual(result['active_tabs'],1)
        self.assertTrue(result['last_backup'])

    def test_log_retry_is_idempotent(self):
        h=self.login(); h['Content-Type']='application/json'
        with patch.object(server,'LOG_IDS',{}):
            raw=json.dumps({'session':'retry','events':[{'id':'row1','note_id':'a'}]})
            self.assertEqual(self.request('POST','/log',raw,h)[0],200)
            self.assertEqual(self.request('POST','/log',raw,h)[0],200)
            self.assertEqual(len((self.data/'logs'/'retry.jsonl').read_text().splitlines()),1)

if __name__=='__main__': unittest.main()
