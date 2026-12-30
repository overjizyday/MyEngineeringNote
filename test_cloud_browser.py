"""Optional browser smoke test. pip install websocket-client; set CHROME_PATH."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from urllib.request import Request,urlopen

from test_cloud import Client,CloudIntegration as Fixture
from cloud_server import CloudHTTP
from cloud_legacy import VERSION
from cloud_store import CloudStore
import pymupdf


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
    def browser_tabs(self,tailnet=False,seed=None):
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
        if seed: seed(fixture)
        options=[]
        if tailnet:
            # Preserve the numeric tailnet URL and Chromium's insecure-context policy.
            # The local socket only supplies the simulated network for this test.
            options=['--proxy-server=http://127.0.0.1:'+str(fixture.http.server_port)]
        directory=tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        chrome=subprocess.Popen([chrome,'--headless=new','--remote-debugging-port=0','--disable-gpu','--no-sandbox',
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
        self.addCleanup(a.ws.close);self.addCleanup(b.ws.close)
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

    def test_bearer_browser_login(self):
        fixture,a,b=self.browser_tabs()
        token=(fixture.root/'token.txt').read_text().strip()
        a.call('Page.navigate',url=fixture.url+'/login')
        wait(lambda:a.js("!!document.querySelector('form')"))
        a.js("document.querySelector('input[name=password]').value="+json.dumps(token)+";document.querySelector('form').requestSubmit();null")
        wait(lambda:a.js("!!window.EN_SYNC && !![...document.querySelectorAll('button')].find(b=>b.textContent==='서버 관리')"))
        self.assertTrue(a.js("localStorage.getItem('EngineeringNote-cloud-bearer-v1')!==null"))
        self.assertEqual(a.js("window.EN_AUTH_HEADERS().Authorization"),'Bearer '+token)

    def test_paged_sync_batches_and_server_status_copy(self):
        def seed(fixture):
            with fixture.db.connection(True) as db:
                for i in range(6):
                    key='seed-%02d'%i
                    fixture.db.save(db,'note',key,1,fixture.note(key,'한'*50000),'edit')
        fixture,a,b=self.browser_tabs(seed=seed)
        b.call('Page.navigate',url='about:blank')
        a.call('Page.bringToFront')
        self.assertEqual(a.js("data.docs.filter(n=>n.id.startsWith('seed-')).length"),6)
        batches=a.js("""(async()=>{
          window.batchCalls=[];const real=window.fetch;
          window.fetch=async(path,init)=>{
            if((path==='/sync'||path==='/log')&&init?.method==='POST'){
              const body=JSON.parse(init.body);
              batchCalls.push({path,count:(body.ops||body.events).length,bytes:new TextEncoder().encode(init.body).length});
            }
            return real(path,init);
          };
          for(let i=0;i<12;i++)data.docs.push({id:'mobile-'+i,title:'Mobile '+i,
            html:i<6?'한'.repeat(50000):'small',updated:Date.now()});
          window.EN_SYNC.capture();
          window.EN_SYNC.logs(Array.from({length:70},(_,i)=>({id:'log-'+i,session:'mobile-log',text:'한'.repeat(1000)})));
          await window.EN_SYNC.flush();
          return batchCalls;
        })()""")
        writes=[x for x in batches if x['path']=='/sync']
        logs=[x for x in batches if x['path']=='/log']
        self.assertEqual(sum(x['count'] for x in writes),12)
        self.assertGreater(len(writes),3)
        self.assertTrue(all(x['count']<=4 and x['bytes']<=256*1024 for x in writes))
        self.assertEqual(sum(x['count'] for x in logs),70)
        self.assertTrue(all(x['count']<=32 and x['bytes']<=256*1024 for x in logs))
        self.assertEqual(len([d for d in fixture.db.state()['docs'] if d['id'].startswith('mobile-')]),12)
        self.assertEqual(len((fixture.root/'logs'/'mobile-log.jsonl').read_text().splitlines()),70)
        # Clipboard API is unavailable on ordinary HTTP. Test the modal-local copy fallback.
        a.js("""Object.defineProperty(navigator,'clipboard',{configurable:true,value:undefined});
          window.copiedStatus=null;
          document.execCommand=command=>{if(command==='copy'){window.copiedStatus=document.activeElement.value;return true}return false};
          [...document.querySelectorAll('button')].find(b=>b.textContent==='서버 관리').click();null""")
        wait(lambda:a.js("!![...document.querySelectorAll('button')].find(b=>b.textContent==='서버 상태 복사'&&!b.disabled)"))
        a.js("[...document.querySelectorAll('button')].find(b=>b.textContent==='서버 상태 복사').click();null")
        copied=a.js("JSON.parse(copiedStatus)")
        self.assertEqual(copied['notes'],20)
        self.assertEqual(copied['version'],VERSION)
        a.js("document.execCommand=()=>false;[...document.querySelectorAll('button')].find(b=>b.textContent==='서버 상태 복사').click();null")
        self.assertEqual(a.js("document.querySelector('textarea[aria-label=\"서버 상태 복사할 텍스트\"]').value"),a.js("copiedStatus"))

    def test_discrete_commands_and_pdf_copy(self):
        fixture,a,b=self.browser_tabs()
        b.call('Page.navigate',url='about:blank')
        a.call('Page.bringToFront')
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));null")
        self.assertEqual(a.js("searchCommands('xor')[0].char"),'⊕')
        self.assertGreaterEqual(a.js("searchCommands('이산구조').length"),40)
        a.text(' /truthtable')
        a.call('Input.dispatchKeyEvent',type='keyDown',key='Tab',code='Tab')
        a.call('Input.dispatchKeyEvent',type='keyUp',key='Tab',code='Tab')
        self.assertEqual(a.js("editor.querySelectorAll('[data-kind=truthtable] .slot').length"),15)
        self.assertIn(r"\begin{array}",a.js("mathLatex(editor.querySelector('[data-kind=truthtable]'))"))
        self.assertIn(r"\pmod{m}",a.js("mathLatex(createTemplate('congruence'))"))
        self.assertIn(r"\forall",a.js("mathLatex(createTemplate('forallstatement'))"))

        with pymupdf.open() as document:
            page=document.new_page()
            for y,words in [(100,['구성','명제의','진리값과']),(140,['다음','문장'])]:
                x=60
                for text in words:
                    page.insert_text((x,y),text,fontname='korea',fontsize=18)
                    x+=pymupdf.get_text_length(text,fontname='korea',fontsize=18)+4
            pdf=base64.b64encode(document.tobytes()).decode()
        a.js(f"""(async()=>{{const input=$('enFile'),files=new DataTransfer();
          files.items.add(new File([Uint8Array.from(atob('{pdf}'),c=>c.charCodeAt(0))],'spacing.pdf',{{type:'application/pdf'}}));
          input.files=files.files;await input.onchange({{target:input}})}})()""")
        wait(lambda:a.js("$('enText').children.length===5"))
        copied=a.js("""(()=>{
          const root=$('enText'),range=document.createRange(),s=getSelection();
          range.selectNodeContents(root);s.removeAllRanges();s.addRange(range);
          const clip=new DataTransfer();
          document.dispatchEvent(new ClipboardEvent('copy',{clipboardData:clip,bubbles:true,cancelable:true}));
          return clip.getData('text/plain');
        })()""")
        self.assertEqual(copied,'구성 명제의 진리값과\n다음 문장')
        # A selection confined to the first row still preserves spaces.
        copied=a.js("""(()=>{
          const root=$('enText'),s=getSelection();
          s.setBaseAndExtent(root.children[0].firstChild,0,root.children[2].firstChild,4);
          const clip=new DataTransfer();
          document.dispatchEvent(new ClipboardEvent('copy',{clipboardData:clip,bubbles:true,cancelable:true}));
          return clip.getData('text/plain');
        })()""")
        self.assertEqual(copied,'구성 명제의 진리값과')
        # Reverse drag with partial words must retain the selected substring.
        copied=a.js("""(()=>{
          const root=$('enText'),s=getSelection();
          s.setBaseAndExtent(root.children[3].firstChild,1,root.children[0].firstChild,1);
          const clip=new DataTransfer();
          document.dispatchEvent(new ClipboardEvent('copy',{clipboardData:clip,bubbles:true,cancelable:true}));
          return clip.getData('text/plain');
        })()""")
        self.assertEqual(copied,'성 명제의 진리값과\n다')

    def test_lecture_export_keyboard_and_download(self):
        from io import BytesIO
        from zipfile import ZipFile
        fixture,a,b=self.browser_tabs(tailnet=True)
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));null")
        a.text(' export-test-content')
        a.js("window.EN_SYNC.flush()")
        a.js("""window.savedExport=null;const originalCreate=URL.createObjectURL;
            URL.createObjectURL=function(blob){if(blob.type==='application/zip')window.savedExport=blob;return originalCreate.call(URL,blob)};null""")
        a.call('Input.dispatchKeyEvent',type='keyDown',key='S',code='KeyS',modifiers=10,windowsVirtualKeyCode=83)
        a.call('Input.dispatchKeyEvent',type='keyUp',key='S',code='KeyS',modifiers=10,windowsVirtualKeyCode=83)
        wait(lambda:a.js("document.getElementById('enDialog').open && document.getElementById('enDialogTitle').textContent==='필기 내보내기'"))
        a.js("document.querySelector('#enDialogBody button').click();null")
        try:
            wait(lambda:a.js('!!window.savedExport'))
        except AssertionError as err:
            raise AssertionError(a.js("[document.getElementById('toast').textContent,document.getElementById('saveStatus').textContent]")) from err
        raw=a.js("window.savedExport.arrayBuffer().then(buf=>btoa(String.fromCharCode(...new Uint8Array(buf))))")
        with ZipFile(BytesIO(base64.b64decode(raw))) as archive:
            self.assertIn('export-test-content',archive.read('note.txt').decode())
            self.assertNotIn('notes.json',archive.namelist())
            self.assertIn('note.html',archive.namelist())
            self.assertIn('note.tex',archive.namelist())
        a.js("document.getElementById('enExportNoteButton').click();null")
        wait(lambda:a.js("document.getElementById('enDialog').open"))
        a.js("document.getElementById('enDialogClose').click();null")
        self.assertFalse(a.js("document.getElementById('enDialog').open"))

    def test_two_tabs_offline_and_conflict(self):
        fixture,a,b=self.browser_tabs()
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));null")
        b.js("switchDoc(data.docs.find(d=>d.id==='b'));null")
        a.text(' from-A');b.text(' from-B')
        a.js('window.EN_SYNC.flush()');b.js('window.EN_SYNC.flush()')
        self.assertTrue(fixture.db.state()['docs'][0]['html'])
        wait(lambda:b.js("data.docs.find(d=>d.id==='a')?.html.includes('from-A')"))
        wait(lambda:a.js('!!navigator.serviceWorker.controller'))
        a.offline(True)
        a.js("window.beforeReload=true;editor.focus();getSelection().collapse(editor,editor.childNodes.length);document.execCommand('insertText',false,' offline-draft');location.reload();null")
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

    def test_single_tab_ack_then_input_before_pull(self):
        fixture,a,b=self.browser_tabs(tailnet=True)
        b.call('Page.navigate',url='about:blank')
        a.call('Page.bringToFront')
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));window.EN_SYNC.flush()")
        a.js("""window.realFetch=window.fetch;window.race={};
         window.fetch=async(path,options)=>{
          if(path==='/sync'&&options?.method==='POST'&&race.armed){
           race.posted=true;
           const response=await realFetch(path,options);
           await new Promise(done=>setTimeout(done,race.delay));
           race.ack=true;
           return response;
          }
          if(String(path).startsWith('/sync?')&&race.ack&&race.armed){
           race.armed=false;
           await new Promise(done=>race.release=done);
          }
          return realFetch(path,options);
         };null""")
        a.text(' ')
        for char in 'abcdefghij'*10:
            a.call('Input.insertText',text=char)
        saved=a.js('editor.textContent')
        a.js('window.EN_SYNC.flush()')
        for delay in (50,300,1000,3000):
            a.js(f'window.race={{armed:true,delay:{delay}}};null')
            a.text(' start'+str(delay))
            a.js('window.saving=window.EN_SYNC.flush();null')
            wait(lambda:a.js('!!race.posted'))
            a.text(' during'+str(delay))
            # Leave the draft unsampled until after the acknowledgement when possible.
            wait(lambda:a.js('!!race.release'))
            a.text(' after'+str(delay))
            selection=a.js("(()=>{const n=getSelection().focusNode;getSelection().setBaseAndExtent(n,1,n,3);return getSelection().toString()})()")
            a.js('persist();race.release();null')
            a.js('window.saving')
            self.assertEqual(a.js('getSelection().toString()'),selection)
            saved+=' start'+str(delay)+' during'+str(delay)+' after'+str(delay)
            docs=fixture.db.state()['docs']
            self.assertFalse([d['id'] for d in docs if d['id'].startswith('conflict-')],delay)
            self.assertEqual(next(d['html'] for d in docs if d['id']=='a'),saved)

    def test_pending_title_note_switch_ime_pdf_and_restart(self):
        fixture,a,b=self.browser_tabs()
        b.call('Page.navigate',url='about:blank')
        a.call('Page.bringToFront')
        a.js("switchDoc(data.docs.find(d=>d.id==='a'));window.EN_SYNC.flush()")
        with pymupdf.open() as document:
            document.new_page().insert_text((50,60),'Annotation test')
            pdf=base64.b64encode(document.tobytes()).decode()
        a.js(f"""(async()=>{{const input=$('enFile'),files=new DataTransfer();
          files.items.add(new File([Uint8Array.from(atob('{pdf}'),c=>c.charCodeAt(0))],'test.pdf',{{type:'application/pdf'}}));
          input.files=files.files;await input.onchange({{target:input}});await window.EN_SYNC.flush()}})()""")
        wait(lambda:a.js("!!$('enText').firstChild"))
        a.js("document.querySelector('[data-tool=rect]').click();null")
        x,y=a.js("const r=$('enStage').getBoundingClientRect();[r.left+15,r.top+15]")
        a.call('Input.dispatchMouseEvent',type='mousePressed',x=x,y=y,button='left',buttons=1,clickCount=1)
        a.call('Input.dispatchMouseEvent',type='mouseReleased',x=x+50,y=y+40,button='left',buttons=0,clickCount=1)
        wait(lambda:a.js('active.pdfs[0].marks.length===1'))
        a.js("""window.realFetch=window.fetch;window.delayed=false;
         window.fetch=async(path,options)=>{
          const response=await realFetch(path,options);
          if(path==='/sync'&&options?.method==='POST'&&!delayed){delayed=true;await new Promise(done=>window.releasePost=done)}
          return response;
         };window.saving=window.EN_SYNC.flush().catch(()=>{});null""")
        wait(lambda:a.js('!!window.releasePost'))
        a.js("$('docTitle').value='제목 변경';$('docTitle').dispatchEvent(new Event('input',{bubbles:true}));switchDoc(data.docs.find(d=>d.id==='b'));null")
        a.text(' ')
        for key in 'sqrt;;':
            a.call('Input.dispatchKeyEvent',type='keyDown',key=key,text=key)
            a.call('Input.dispatchKeyEvent',type='keyUp',key=key)
        self.assertTrue(a.js("!!editor.querySelector('.math[data-kind=sqrt]')"))
        a.call('Input.imeSetComposition',text='한',selectionStart=1,selectionEnd=1)
        self.assertTrue(a.js('composing'))
        a.js('releasePost();null')
        time.sleep(.25)
        self.assertTrue(a.js('composing'))
        a.call('Input.insertText',text='한글')
        a.call('Input.insertText',text='입력')
        a.js('window.EN_SYNC.flush()')
        self.assertIn('한글입력',a.js('cleanEditorHTML()'))
        a.offline(True);a.text(' offline restart');time.sleep(.35)
        fixture.close()
        fixture.db=CloudStore(fixture.root/'cloud.sqlite3')
        fixture.http=CloudHTTP(fixture.config,fixture.db)
        fixture.thread=threading.Thread(target=fixture.http.serve_forever,daemon=True);fixture.thread.start()
        a.offline(False);a.js('window.EN_SYNC.flush()')
        docs={d['id']:d for d in fixture.db.state()['docs']}
        self.assertEqual(set(docs),{'a','b'})
        self.assertEqual(docs['a']['title'],'제목 변경')
        self.assertEqual(len(docs['a']['pdfs'][0]['marks']),1)
        self.assertEqual(docs['b']['html'],a.js('cleanEditorHTML()'))
        self.assertIn('offline restart',docs['b']['html'])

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
