from datetime import date
from contextlib import closing
import hashlib
import http.cookiejar
import io
import ipaddress
import json
import os
from pathlib import Path
import socket
import sqlite3
import ssl
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from argparse import Namespace
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, Request, urlopen
from zipfile import ZipFile

import pymupdf
import cloud_legacy as server
from cloud_backup import maintain_backups,write_archive
from cloud_server import CloudHTTP,PASSWORD_ROUNDS,read_config
from cloud_store import CloudStore,FEED_PAGE_ROWS,FEED_PAGE_BYTES
from manage_release import check_health, restore_database
from migrate_local_data import migrate
from cloud_transport import configure_tailnet_http, direct_opener, server_url, source_allowed


TEST_TAILNET_IP='100.99.123.1'


class SimulatedTailnetHTTP(CloudHTTP):
    """Use a real HTTP socket but model the private IP attachment in an isolated test."""
    def server_bind(self):
        self.server_address=('127.0.0.1',0)
        super().server_bind()

    def get_request(self):
        connection,(_,port)=super().get_request()
        return connection,('100.99.123.2',port)

    def handle_error(self,request,client_address):
        # Chromium can abandon background proxy connections during the test.
        if not isinstance(sys.exc_info()[1],ConnectionError):
            super().handle_error(request,client_address)


class Client:
    def __init__(self,url):
        self.url=url
        self.jar=http.cookiejar.CookieJar()
        self.client=direct_opener(url,HTTPCookieProcessor(self.jar))
        self.csrf=None

    def raw(self,path,body=None,csrf=True,origin=None):
        headers={}
        if body is not None:
            headers['Origin']=origin or self.url
            headers['Content-Type']='application/octet-stream' if isinstance(body,bytes) else 'application/json'
            if csrf and self.csrf:
                headers['X-Local-Token']=self.csrf
            if not isinstance(body,bytes):
                body=json.dumps(body).encode()
        with self.client.open(Request(self.url+path,body,headers),timeout=10) as response:
            return response.read()

    def json(self,*args,**kwargs):
        return json.loads(self.raw(*args,**kwargs))

    def login(self):
        self.raw('/auth/login',urlencode({'password':'integration-test-only'}).encode())
        self.csrf=self.json('/sync/session')['csrf']
        return self

    def change(self,client,op,key,base,value):
        return self.json('/sync',{'client':client,'ops':[dict(op=op,id=key,kind='note',base=base,value=value)]})['results'][0]


class CloudIntegration(unittest.TestCase):
    def setUp(self,tailnet=False):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/'data'
        server.configure_data(self.root)
        salt=b'test-salt-private'
        digest=hashlib.pbkdf2_hmac('sha256',b'integration-test-only',salt,PASSWORD_ROUNDS).hex()
        (self.root/'password.json').write_text(json.dumps({'salt':salt.hex(),'hash':digest}))
        self.db=CloudStore(self.root/'cloud.sqlite3')
        self.db.import_initial({'docs':[self.note('a','old'),self.note('b','other')], 'folders':[{'id':'folder','name':'기존 폴더'}]})
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        bind=TEST_TAILNET_IP if tailnet else '127.0.0.1'
        port=8763 if tailnet else port
        self.url=f'http://{bind}:{port}'
        self.config={'bind':bind,'origin':self.url,'port':port,'data_dir':str(self.root),'backup_dir':str(self.root/'backups')}
        listener=SimulatedTailnetHTTP if tailnet else CloudHTTP
        self.http=listener(self.config,self.db)
        self.thread=threading.Thread(target=self.http.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.http.shutdown();self.http.server_close();self.thread.join()

    @staticmethod
    def note(id,value):
        return {'id':id,'title':id,'html':value,'folderId':'folder'}

    def fails(self,status,fn):
        with self.assertRaises(HTTPError) as e:
            fn()
        self.assertEqual(e.exception.code,status)

    def test_login_csrf_and_legacy_state(self):
        anonymous=Client(self.url)
        self.fails(401,lambda:anonymous.raw('/state'))
        self.fails(401,lambda:anonymous.raw('/sync/admin'))
        self.assertIn(b'/cloud.js',anonymous.raw('/cloud-shell'))
        self.assertNotIn(b'__LOCAL_TOKEN__',anonymous.raw('/cloud-shell'))
        c=Client(self.url).login()
        self.fails(403,lambda:c.raw('/log',{},csrf=False))
        self.fails(403,lambda:c.raw('/log',{},origin='https://unrelated.invalid'))
        self.fails(409,lambda:c.raw('/state',{'docs':[self.note('a','overwrite')]}))
        self.assertEqual(c.json('/sync/admin')['notes'],2)
        c.json('/auth/logout',{})
        self.fails(401,lambda:c.raw('/sync/admin'))

    def test_bearer_login_without_origin_registration_and_lecture_zip(self):
        token=(self.root/'token.txt').read_text().strip()
        c=Client(self.url)
        auth={'Authorization':'Bearer '+token}
        with c.client.open(Request(self.url+'/auth/login',b'',{**auth,'Origin':'http://alternate.invalid'})) as response:
            self.assertEqual(response.status,200)
        self.fails(401,lambda:c.raw('/state'))
        self.fails(401,lambda:c.raw('/sync',{'client':'a','ops':[]}))
        with c.client.open(Request(self.url+'/state',headers={**auth,'Host':'alternate.invalid'})) as response:
            self.assertEqual(len(json.load(response)['state']['docs']),2)
        payload={'note_id':'a','note_html':'old','exports':{'html':'<p>old</p>','tex':'old','text':'old'}}
        headers={**auth,'Content-Type':'application/json','Origin':'http://alternate.invalid'}
        with c.client.open(Request(self.url+'/export-lecture',json.dumps(payload).encode(),headers)) as response:
            with ZipFile(io.BytesIO(response.read())) as z:
                self.assertEqual(set(z.namelist()),{'note.html','note.tex','note.txt'})
                self.assertEqual(z.read('note.txt'),b'old')
        payload['note_html']='stale'
        self.fails(409,lambda:c.client.open(Request(self.url+'/export-lecture',json.dumps(payload).encode(),headers)))
        self.fails(401,lambda:c.client.open(Request(self.url+'/state',headers={'Authorization':'Bearer wrong'})))
        self.fails(401,lambda:c.client.open(Request(self.url+'/auth/login',b'',{'Authorization':'Bearer wrong','Origin':'http://alternate.invalid'})))

    def test_incremental_concurrency_replay_and_recovery(self):
        a,b=Client(self.url).login(),Client(self.url).login()
        head=a.json('/sync?client=a')
        self.assertTrue(head['reset'])
        a.change('a','x','a',1,self.note('a','changed A'))
        b.change('b','y','b',1,self.note('b','changed B'))
        diff=b.json('/sync?client=b&since='+str(head['cursor']))
        self.assertEqual({r['id'] for r in diff['entities']},{'a','b'})
        conflict=b.change('b','stale','a',1,self.note('a','offline draft'))
        self.assertEqual(conflict['status'],'conflict')
        self.assertEqual(conflict['copy']['value']['html'],'offline draft')
        comparison=b.json('/sync/conflict?id='+conflict['copy']['id'])
        self.assertEqual(comparison['original']['id'],'a')
        self.assertFalse(comparison['duplicate'])
        self.assertEqual(conflict,b.change('b','stale','a',1,self.note('a','offline draft')))
        self.fails(400,lambda:b.change('b','stale','a',1,self.note('a','changed request')))
        deletion=b.change('b','deletion','a',1,None)
        self.assertEqual(deletion['status'],'conflict')
        self.assertEqual(deletion['entity']['value']['html'],'changed A')
        a.change('a','delete','b',2,None)
        result=b.change('b','edit_deleted','b',2,self.note('b','kept after deletion'))
        self.assertEqual(result['copy']['value']['html'],'kept after deletion')
        history=a.json('/sync/history?id=a')
        recovered=a.json('/sync/recover',{'id':'a','seq':history[-1]['seq']})
        self.assertEqual(recovered['value']['html'],'old')
        reopened=CloudStore(self.root/'cloud.sqlite3')
        self.assertIn('changed A',[d['html'] for d in reopened.state()['docs']])

    def test_paged_snapshot_and_incremental_sync_with_concurrent_changes(self):
        writer,mobile=Client(self.url).login(),Client(self.url).login()
        with self.db.connection(True) as db:
            for i in range(24):
                key='bulk-%02d'%i
                html='한'*30000 if i<8 else 'small'
                self.db.save(db,'note',key,1,self.note(key,html),'edit')
        def fetch(**params):
            raw=mobile.raw('/sync?'+urlencode({'client':'mobile','paged':'1',**params}))
            page=json.loads(raw)
            self.assertLessEqual(len(page['entities']),FEED_PAGE_ROWS)
            self.assertLessEqual(len(raw),FEED_PAGE_BYTES)
            return page
        page=fetch()
        first_cursor=page['cursor']
        self.assertTrue(page['reset'])
        self.assertTrue(page['snapshot'])
        self.assertTrue(page['more'])
        entities={}
        def merge(current):
            for item in current['entities']:
                key=(item['kind'],item['id'])
                if key not in entities or item['revision']>=entities[key]['revision']:
                    entities[key]=item
        merge(page)
        # A key before the page cursor, a previously read note edit, and a deletion
        # during paging must all appear after incremental catch-up.
        writer.change('writer','new','00-before',0,self.note('00-before','new'))
        writer.change('writer','edit','a',1,self.note('a','updated'))
        writer.change('writer','delete','bulk-06',1,None)
        requests=1
        while page['more']:
            old=page
            page=fetch(snapshot=json.dumps(page['snapshot'])) if page.get('snapshot') else fetch(since=page['cursor'])
            if old.get('snapshot'):
                self.assertEqual(page['cursor'],first_cursor)
                self.assertFalse(page['reset'])
            merge(page)
            requests+=1
            self.assertLess(requests,50)
        self.assertGreater(requests,3)
        self.assertEqual(entities[('note','a')]['value']['html'],'updated')
        self.assertEqual(entities[('note','00-before')]['value']['html'],'new')
        self.assertIsNone(entities[('note','bulk-06')]['value'])
        expected={x['id']:x['html'] for x in self.db.state()['docs']}
        actual={item['id']:item['value']['html'] for item in entities.values() if item['kind']=='note' and item['value']}
        self.assertEqual(actual,expected)
        cursor=page['cursor']
        with self.db.connection(True) as db:
            for i in range(20):
                key='later-%02d'%i
                self.db.save(db,'note',key,1,self.note(key,'글'*30000),'edit')
        ids=[]
        while True:
            page=fetch(since=cursor)
            self.assertGreater(page['cursor'],cursor)
            cursor=page['cursor']
            ids.extend(x['id'] for x in page['entities'])
            if not page['more']: break
        self.assertEqual(ids,['later-%02d'%i for i in range(20)])

    def test_paged_sync_single_large_record_and_legacy_compatibility(self):
        c=Client(self.url).login()
        head=c.json('/sync?client=legacy')
        self.assertTrue(head['reset'])
        self.assertFalse(head['more'])
        self.assertNotIn('snapshot',head)
        c.change('writer','large','large',0,self.note('large','글'*100000))
        c.change('writer','small','small',0,self.note('small','next'))
        page=c.json('/sync?'+urlencode({'client':'mobile','paged':'1','since':head['cursor']}))
        self.assertEqual([x['id'] for x in page['entities']],['large'])
        self.assertTrue(page['more'])
        final=c.json('/sync?'+urlencode({'client':'mobile','paged':'1','since':page['cursor']}))
        self.assertEqual([x['id'] for x in final['entities']],['small'])
        self.assertFalse(final['more'])
        # A malformed snapshot cursor must not silently skip any data.
        self.fails(400,lambda:c.json('/sync?client=mobile&paged=1&snapshot=%7B%7D'))

    def test_migration_pdf_marks_logs_backup_and_restore(self):
        c=Client(self.url).login()
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((50,60),'asset')
            pdf.embfile_add('payload',os.urandom(16*1024**2))
            raw=pdf.tobytes()
        key=hashlib.sha256(raw).hexdigest()
        self.assertEqual(c.json('/upload',raw),{'id':key,'pages':1})
        self.assertEqual(c.raw('/original?id='+key),raw)
        self.assertTrue(c.json('/page?id='+key+'&p=1')['words'])
        note={**self.note('a','notes'), 'pdfs':[{'id':key,'name':'test','marks':[{'type':'rect','id':'mark'}]}]}
        c.change('client','mark','a',1,note)
        self.assertEqual(c.json('/state')['state']['docs'][0]['pdfs'][0]['marks'][0]['id'],'mark')
        event={'session':'lecture','events':[{'id':'log1','type':'lecture_start'}]}
        c.json('/log',event);c.json('/log',event)
        self.assertEqual(len(c.raw('/logs?session=lecture').splitlines()),1)
        raw_zip=c.raw('/backup')
        with ZipFile(io.BytesIO(raw_zip)) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read('pdf/'+key+'.pdf'),raw)
        restored=c.json('/sync/import',raw_zip)
        self.assertEqual(restored['assets']['pdf/'+key+'.pdf'],key)
        self.assertTrue(c.json('/sync/import',raw_zip)['duplicate'])
        dest=maintain_backups(self.db,self.root,self.config)
        self.assertEqual(dest.name,'daily-'+date.today().isoformat()+'.zip')
        self.assertEqual(len(list(dest.parent.glob('*.zip'))),5)
        with closing(sqlite3.connect(dest.with_suffix('.sqlite3'))) as archive_db:
            self.assertEqual(archive_db.execute('select count(*) from sessions').fetchone()[0],0)
            self.assertGreater(archive_db.execute('select count(*) from changes').fetchone()[0],0)
        unsafe=io.BytesIO()
        with ZipFile(unsafe,'w') as z:
            z.writestr('notes.json','{"docs":[]}');z.writestr('../bad','unsafe name')
        self.fails(400,lambda:c.json('/sync/import',unsafe.getvalue()))

    def test_tailnet_http_address_policy_and_switch(self):
        path=self.root/'settings.json'
        for bind,origin in [('0.0.0.0',f'http://{TEST_TAILNET_IP}:8763'),('192.168.0.1','http://192.168.0.1:8763'),
                            (TEST_TAILNET_IP,'http://example.invalid'),(TEST_TAILNET_IP,'http://100.99.123.9:8763'),
                            (TEST_TAILNET_IP,f'http://{TEST_TAILNET_IP}:8764'),('127.0.0.1',f'http://{TEST_TAILNET_IP}:8763')]:
            path.write_text(json.dumps({'bind':bind,'origin':origin,'port':8763}))
            with self.assertRaises(ValueError):
                read_config(path)
        initial={'bind':TEST_TAILNET_IP,'origin':'https://old.example:8764','port':8764,'data_dir':str(self.root),
                 'cert':'unused.crt','key':'unused.key','backup_dir':'retained','daily_keep':19}
        path.write_text(json.dumps(initial))
        before=(self.root/'password.json').read_bytes(),self.db.state()
        self.assertEqual(configure_tailnet_http(path,TEST_TAILNET_IP),f'http://{TEST_TAILNET_IP}:8763')
        updated=read_config(path)
        self.assertEqual(updated['port'],8763)
        self.assertEqual(updated['cert'],initial['cert'])
        self.assertEqual(updated['key'],initial['key'])
        self.assertEqual(updated['backup_dir'],initial['backup_dir'])
        self.assertEqual(updated['daily_keep'],19)
        self.assertEqual(before,((self.root/'password.json').read_bytes(),self.db.state()))
        self.assertEqual(configure_tailnet_http(path,'fd7a:115c:a1e0::123'),'http://[fd7a:115c:a1e0::123]:8763')
        self.assertEqual(read_config(path)['bind'],'fd7a:115c:a1e0::123')
        self.assertEqual(configure_tailnet_http(path,TEST_TAILNET_IP,8765),f'http://{TEST_TAILNET_IP}:8765')
        self.assertEqual(read_config(path)['port'],8765)
        self.assertEqual(server_url(f'http://{TEST_TAILNET_IP}:8763/'),f'http://{TEST_TAILNET_IP}:8763')
        with self.assertRaises(ValueError):
            server_url('http://192.168.100.2:8763')
        own=ipaddress.ip_address(TEST_TAILNET_IP)
        self.assertTrue(source_allowed(own,'100.99.123.2',False))
        for peer in ('127.0.0.1','192.168.1.50','8.8.8.8'):
            self.assertFalse(source_allowed(own,peer,False))

    def test_serve_proxy_configuration_and_login(self):
        path=Path(self.tmp.name)/'proxy-config.json'
        path.write_text(json.dumps(self.config),encoding='utf-8')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        origin=configure_tailnet_http(path,TEST_TAILNET_IP,port,serve_proxy=True,
                                     update_ref='dev/v0.4.0')
        cfg=read_config(path)
        self.assertEqual(cfg['bind'],'127.0.0.1')
        self.assertEqual(cfg['origin'],origin)
        self.assertEqual(cfg['data_dir'],str(self.root))
        self.assertEqual(cfg['update_ref'],'dev/v0.4.0')
        for invalid in ({'tailscale_proxy':False},{'bind':TEST_TAILNET_IP},
                        {'origin':f'http://127.0.0.1:{port}'},
                        {'origin':f'http://{TEST_TAILNET_IP}:{port+1}'}):
            path.write_text(json.dumps({**cfg,**invalid}),encoding='utf-8')
            with self.assertRaises(ValueError):
                read_config(path)
        path.write_text(json.dumps(cfg),encoding='utf-8')
        http=CloudHTTP(cfg,self.db)
        thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
        direct=socket.create_connection
        def route(destination,*args,**kwargs):
            if destination==(TEST_TAILNET_IP,port):
                destination=http.server_address
            return direct(destination,*args,**kwargs)
        try:
            check_health(cfg)
            with patch('socket.create_connection',route):
                client=Client(origin)
                self.fails(401,lambda:client.raw('/state'))
                client.login()
                self.fails(403,lambda:client.json('/sync',{'client':'a','ops':[]},
                                                 origin='https://unrelated.invalid'))
                self.fails(403,lambda:client.client.open(
                    Request(origin+'/state',headers={'Host':'unrelated.invalid'})))
            self.assertFalse(source_allowed(ipaddress.ip_address('127.0.0.1'),'100.99.123.2',False))
        finally:
            http.shutdown();http.server_close();thread.join()
        configure_tailnet_http(path,TEST_TAILNET_IP,port)
        self.assertNotIn('tailscale_proxy',read_config(path))

    def test_tailnet_http_login_migration_and_update_health(self):
        fixture=CloudIntegration()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp(tailnet=True)
        direct=socket.create_connection

        def route(destination,*args,**kwargs):
            if destination==(TEST_TAILNET_IP,8763):
                destination=fixture.http.server_address
            return direct(destination,*args,**kwargs)

        with patch('socket.create_connection',route):
            c=Client(fixture.url).login()
            cookie=next(iter(c.jar))
            self.assertEqual(cookie.name,'engineering_session_http')
            self.assertFalse(cookie.secure)
            self.assertTrue(cookie.has_nonstandard_attr('HttpOnly'))
            self.assertEqual(cookie.get_nonstandard_attr('SameSite'),'Strict')
            self.fails(403,lambda:c.json('/sync',{'client':'a','ops':[]},csrf=False))
            self.fails(403,lambda:c.json('/sync',{'client':'a','ops':[]},origin='https://unrelated.invalid'))
            self.fails(403,lambda:c.client.open(Request(fixture.url+'/state',headers={'Host':'unrelated.invalid'})))
            check_health({**fixture.config,'tls_ca':'does-not-exist-and-is-not-needed.pem'})
            root=Path(fixture.tmp.name)/'windows-data'
            root.mkdir()
            (root/'notes.json').write_text(json.dumps({'docs':[fixture.note('migrated','HTTP migration')]}),encoding='utf-8')
            exported=root/'before.zip'
            args=Namespace(server=fixture.url,data=root,backup=exported,ca='not-needed.pem')
            with patch('migrate_local_data.getpass.getpass',return_value='integration-test-only'):
                migrate(args)
            self.assertTrue(exported.is_file())
            self.assertIn('HTTP migration',[doc['html'] for doc in fixture.db.state()['docs']])

    def test_update_database_rollback(self):
        snap=Path(self.tmp.name)/'before-update.sqlite3'
        with self.db.connection() as source:
            target=sqlite3.connect(snap)
            source.backup(target)
            target.close()
        c=Client(self.url).login()
        c.change('admin','experimental','a',1,self.note('a','post-update'))
        with server.LOCK:
            restore_database(self.root,snap)
        self.assertIn('old',[d['html'] for d in CloudStore(self.root/'cloud.sqlite3').state()['docs']])

    def test_tls_and_local_runtime(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        url=f'http://127.0.0.1:{port}'
        process=subprocess.Popen([sys.executable,'-B','cloud_legacy.py','--no-browser','--port',str(port),
                                  '--data',str(self.root/'local-mode')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                try:
                    with urlopen(url,timeout=2) as response:
                        self.assertIn(('v'+server.VERSION).encode(),response.read())
                    break
                except OSError:
                    time.sleep(.08)
            else:
                self.fail('Windows local mode did not start')
            self.assertIsNone(Client(url).json('/state')['state'])
        finally:
            process.terminate();process.wait(timeout=10)
        git_openssl=Path('C:/Program Files/Git/usr/bin/openssl.exe')
        engine=shutil.which('openssl') or (str(git_openssl) if git_openssl.is_file() else None)
        if not engine:
            self.skipTest('Local mode passed, OpenSSL unavailable for the TLS fixture')
        cert=Path(self.tmp.name)/'test.crt';key=Path(self.tmp.name)/'test.key'
        subprocess.run([engine,'req','-x509','-nodes','-newkey','rsa:2048','-keyout',str(key),'-out',str(cert),'-days','1',
                        '-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost,IP:127.0.0.1'],capture_output=True,check=True,timeout=20)
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        origin=f'https://localhost:{port}'
        cfg={**self.config,'origin':origin,'port':port,'cert':str(cert),'key':str(key)}
        https=CloudHTTP(cfg,self.db)
        thread=threading.Thread(target=https.serve_forever,daemon=True);thread.start()
        try:
            context=ssl.create_default_context(cafile=str(cert))
            request=Request(origin+'/auth/login',urlencode({'password':'integration-test-only'}).encode(),{'Origin':origin})
            # Leave the redirect unfollowed to inspect the cookie that was issued over TLS.
            import http.client
            with closing(http.client.HTTPSConnection('localhost',port,context=context,timeout=5)) as connection:
                connection.request('POST','/auth/login',request.data,dict(request.header_items()))
                response=connection.getresponse()
                self.assertEqual(response.status,303)
                self.assertIn('Secure',response.getheader('Set-Cookie'))
                self.assertIn('HttpOnly',response.getheader('Set-Cookie'))
        finally:
            https.shutdown();https.server_close();thread.join()


if __name__=='__main__':
    unittest.main()
