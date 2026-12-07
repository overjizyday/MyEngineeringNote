"""HTTP integration tests for authenticated private remote hosting."""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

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
                                  (server.args,'public_origin',[])]:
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

    def login(self,origin=None,host=None):
        headers={'Authorization':'Bearer '+self.token}
        if origin: headers['Origin']=origin
        if host: headers['Host']=host
        status,result,_=self.request('POST','/login',headers=headers)
        self.assertEqual(status,200)
        self.assertIn('HttpOnly',result['Set-Cookie'])
        self.assertIn('SameSite=Strict',result['Set-Cookie'])
        if origin and origin.startswith('https:'): self.assertIn('Secure',result['Set-Cookie'])
        return {**headers,'Cookie':result['Set-Cookie'].split(';')[0]}

    def test_authentication_and_private_reads(self):
        self.assertEqual(server.load_token(self.data),self.token)
        status,_,html=self.request('GET','/')
        self.assertEqual(status,200)
        self.assertIn(b'/login',html); self.assertNotIn(self.token.encode(),html)
        for path in ('/state','/backup','/original?id='+'a'*64,'/render?id='+'a'*64,'/logs?session=abc','/capture?id='+'a'*64):
            self.assertEqual(self.request('GET',path)[0],401,path)
        self.assertEqual(self.request('POST','/login',headers={'Authorization':'Bearer wrong'})[0],401)
        headers=self.login()
        status,_,html=self.request('GET','/',headers=headers)
        self.assertEqual(status,200); self.assertNotIn(self.token.encode(),html)
        self.assertNotIn(b'__LOCAL_TOKEN__',html)
        self.assertEqual(self.request('GET','/state',headers=headers)[0],200)
        self.assertEqual(self.request('GET','/backup',headers=headers)[0],200)
        self.assertEqual(self.request('GET','/state',headers={'Authorization':'Bearer '+self.token})[0],200)
        self.assertEqual(self.request('GET','/state',headers={'Cookie':headers['Cookie']})[0],401)
        self.assertEqual(self.request('GET','/backup',headers={'Cookie':headers['Cookie']})[0],401)

    def test_bearer_required_and_stale_writes(self):
        a=self.login(); b=self.login()
        for h in (a,b):
            h['Content-Type']='application/json'; h['X-State-Revision']='empty'
        raw=json.dumps({'docs':[{'id':'a','html':'first'}]})
        self.assertEqual(self.request('POST','/state',raw,{**a,'Authorization':'Bearer wrong'})[0],401)
        self.assertEqual(self.request('POST','/state',raw,{'Cookie':a['Cookie'],'X-State-Revision':'empty'})[0],401)
        self.assertEqual(self.request('POST','/state',raw,a)[0],200)
        self.assertEqual(self.request('POST','/state',json.dumps({'docs':[{'id':'b'}]}),b)[0],409)
        self.assertEqual(json.loads((self.data/'notes.json').read_text())['docs'][0]['id'],'a')

    def test_proxy_direct_and_magicdns_without_registration(self):
        for origin,host in [('https://device.example.ts.net:8443','device.example.ts.net:8443'),
                            ('https://another.example.ts.net','127.0.0.1:8764'),
                            ('http://100.99.1.2:8764','100.99.1.2:8764'),
                            ('http://chromebook:8764','chromebook:8764')]:
            with self.subTest(origin=origin):
                headers=self.login(origin,host)
                self.assertEqual(self.request('GET','/state',headers=headers)[0],200)
                self.assertEqual(self.request('GET','/state',headers={'Authorization':'Bearer wrong','Host':host})[0],401)
                code,response,_=self.request('POST','/logout',headers=headers)
                self.assertEqual(code,200)
                self.assertIn('Max-Age=0',response['Set-Cookie'])
        self.assertEqual(self.request('POST','/login',headers={'Origin':'https://untrusted.invalid'})[0],401)

    def test_native_pdf_and_capture_cookie_is_read_only(self):
        import pymupdf
        pdf=pymupdf.open()
        pdf.new_page()
        raw=pdf.tobytes(); pdf.close()
        h=self.login('https://device.example.ts.net:8443','device.example.ts.net:8443')
        status,_,body=self.request('POST','/upload',raw,h)
        self.assertEqual(status,200)
        ident=json.loads(body)['id']; cookie={'Cookie':h['Cookie']}
        self.assertEqual(self.request('GET','/original?id='+ident,headers=cookie)[2],raw)
        status,_,png=self.request('GET','/render?id='+ident+'&p=1',headers=cookie)
        self.assertEqual(status,200); self.assertTrue(png.startswith(b'\x89PNG'))
        status,_,body=self.request('POST','/paste-image',png,h)
        self.assertEqual(status,200)
        capture=json.loads(body)['id']
        self.assertEqual(self.request('GET','/capture?id='+capture,headers=cookie)[0],200)
        self.assertEqual(self.request('GET','/capture?id='+capture,headers={**cookie,'Sec-Fetch-Site':'cross-site'})[0],401)
        self.assertEqual(self.request('GET','/capture?id='+capture)[0],401)
        self.assertEqual(self.request('POST','/upload',raw,cookie)[0],401)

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
