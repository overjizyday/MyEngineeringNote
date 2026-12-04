"""Optional browser smoke test. pip install websocket-client; set CHROME_PATH."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from urllib.request import Request,urlopen

from test_cloud import Client,CloudIntegration as Fixture


def wait(fn,seconds=15):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            value=fn()
            if value:
                return value
        except (OSError,AssertionError):
            pass
        time.sleep(.1)
    raise AssertionError('Browser condition timed out')


class Tab:
    def __init__(self,target):
        import websocket
        self.ws=websocket.create_connection(target['webSocketDebuggerUrl'],suppress_origin=True,timeout=20)
        self.serial=0
        self.call('Page.enable')
        self.call('Network.enable')

    def call(self,method,**params):
        self.serial+=1
        self.ws.send(json.dumps(dict(id=self.serial,method=method,params=params)))
        while True:
            message=json.loads(self.ws.recv())
            if message.get('id')==self.serial:
                assert 'error' not in message,message
                return message['result']

    def js(self,expr):
        r=self.call('Runtime.evaluate',expression=expr,awaitPromise=True,returnByValue=True)
        assert 'exceptionDetails' not in r,r.get('exceptionDetails')
        return r['result'].get('value')

    def text(self,body):
        self.js('place(endRange());null')
        self.call('Input.insertText',text=body)

    def offline(self,state):
        self.call('Network.emulateNetworkConditions',offline=state,latency=0,downloadThroughput=-1,uploadThroughput=-1)


class BrowserIntegration(unittest.TestCase):
    def browser_tabs(self,tailnet=False):
        chrome=os.environ.get('CHROME_PATH','C:/Program Files/Google/Chrome/Application/chrome.exe')
        if not Path(chrome).exists():
            self.skipTest('CHROME_PATH is not available')
        try:
            import websocket
        except ImportError:
            self.skipTest('websocket-client is not installed')
        fixture=Fixture()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp(tailnet=tailnet)
        options=[]
        if tailnet:
            # Preserve the numeric tailnet URL and Chromium's insecure-context policy.
            # The local socket only supplies the simulated network for this test.
            options=['--proxy-server=http://127.0.0.1:'+str(fixture.http.server_port)]
        directory=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        chrome=subprocess.Popen([chrome,'--headless=new','--remote-debugging-port=0','--disable-gpu',
                                 '--user-data-dir='+directory.name,'--no-first-run','--disable-background-networking',
                                 *options,'about:blank'],
                                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.addCleanup(lambda:(chrome.terminate(),chrome.wait(timeout=10)))
        port=wait(lambda:(Path(directory.name)/'DevToolsActivePort').read_text().splitlines())[0]
        address=f'http://127.0.0.1:{port}'
        def api(path,method='GET'):
            with urlopen(Request(address+path,method=method),timeout=4) as r:
                return json.load(r)
        a=Tab(api('/json/list')[0]);b=Tab(api('/json/new?about:blank','PUT'))
        if not tailnet:
            client=Client(fixture.url).login()
            cookie=next(iter(client.jar))
            a.call('Network.setCookie',name=cookie.name,value=cookie.value,url=fixture.url,httpOnly=True)
        for tab in (a,b):
            tab.call('Page.navigate',url=fixture.url)
            page=wait(lambda:tab.js("document.querySelector('form[action=\"/auth/login\"]')?'login':window.EN_SYNC?'app':null"))
            if page=='login':
                tab.js("document.querySelector('input[name=password]').value='integration-test-only';document.querySelector('form').requestSubmit();null")
            try:
                wait(lambda:tab.js("!![...document.querySelectorAll('button')].find(b=>b.textContent==='서버 관리')"))
            except AssertionError as error:
                raise AssertionError(tab.js("[location.href,document.getElementById('saveStatus')?.textContent,document.body.innerText.slice(0,180)]")) from error
        self.assertNotEqual(a.js("sessionStorage.getItem('enCloudClient')"),b.js("sessionStorage.getItem('enCloudClient')"))
        return fixture,a,b

    def test_two_tabs_offline_and_conflict(self):
        fixture,a,b=self.browser_tabs()
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));null")
        b.js("switchDoc(data.docs.find(d=>d.id==='b'));null")
        a.text(' from-A');b.text(' from-B')
        a.js('window.EN_SYNC.flush()');b.js('window.EN_SYNC.flush()')
        self.assertTrue(fixture.db.state()['docs'][0]['html'])
        wait(lambda:b.js("data.docs.find(d=>d.id==='a')?.html.includes('from-A')"))
        wait(lambda:a.js('!!navigator.serviceWorker.controller'))
        a.offline(True);a.text(' offline-draft');time.sleep(.55)
        a.js('window.beforeReload=true;null');a.call('Page.reload')
        wait(lambda:a.js("!window.beforeReload && typeof editor!=='undefined' && editor.textContent.includes('offline-draft')"))
        b.js("switchDoc(data.docs.find(d=>d.id==='a'));null")
        b.text(' server-wins');b.js('window.EN_SYNC.flush()')
        a.offline(False);a.js('window.EN_SYNC.flush()')
        docs=fixture.db.state()['docs']
        self.assertTrue(any(d['id']=='a' and 'server-wins' in d['html'] for d in docs),docs)
        self.assertTrue(any(d['id'].startswith('conflict-') and 'offline-draft' in d['html'] for d in docs),docs)
        a.text(' ')
        for char in 'sqrt;;':
            a.call('Input.dispatchKeyEvent',type='keyDown',key=char,text=char)
            a.call('Input.dispatchKeyEvent',type='keyUp',key=char)
        self.assertTrue(a.js("!!editor.querySelector('.math[data-kind=sqrt]')"))
        a.call('Input.imeSetComposition',text='한',selectionStart=1,selectionEnd=1)
        a.call('Input.insertText',text='한글')
        self.assertIn('한글',a.js('editor.textContent'))
        a.call('Emulation.setDeviceMetricsOverride',width=390,height=844,mobile=True,deviceScaleFactor=2)
        self.assertEqual(a.js("getComputedStyle(document.querySelector('.en-mobile-tools')).display"),'flex')

    def test_tailnet_http_password_and_online_sync_without_secure_context(self):
        fixture,a,b=self.browser_tabs(tailnet=True)
        for tab in (a,b):
            self.assertEqual(tab.js('location.origin'),fixture.url)
            self.assertFalse(tab.js('isSecureContext'))
            self.assertFalse(tab.js("'serviceWorker' in navigator"))
            self.assertEqual(tab.js('typeof crypto.randomUUID'),'undefined')
            self.assertTrue(tab.js('!!indexedDB'))
            self.assertNotIn('engineering_session_http',tab.js('document.cookie'))
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));null")
        b.js("switchDoc(data.docs.find(d=>d.id==='b'));null")
        a.text(' HTTP sync A');a.js('window.EN_SYNC.flush()')
        # Tab B remains on a different note while automatically receiving A's edit.
        wait(lambda:b.js("data.docs.find(d=>d.id==='a')?.html.includes('HTTP sync A')"))
        self.assertEqual(b.js('active.id'),'b')
        b.text(' HTTP sync B');b.js('window.EN_SYNC.flush()')
        a.call('Page.bringToFront')
        wait(lambda:a.js("data.docs.find(d=>d.id==='b')?.html.includes('HTTP sync B')"))
        a.offline(True)
        a.text(' HTTP offline draft')
        wait(lambda:a.js("""new Promise(resolve=>{
         const opening=indexedDB.open('engineeringnote-cloud');
         opening.onsuccess=()=>{
          const db=opening.result,r=db.transaction('clients').objectStore('clients').get(sessionStorage.getItem('enCloudClient'));
          r.onsuccess=()=>{resolve(!!r.result?.out.some(op=>op.value?.html?.includes('HTTP offline draft')));db.close()};
         };
        })"""))
        a.offline(False);a.js('window.EN_SYNC.flush()')
        self.assertTrue(any('HTTP offline draft' in doc['html'] for doc in fixture.db.state()['docs']))


if __name__=='__main__':
    unittest.main()
