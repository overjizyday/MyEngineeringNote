"""Single-owner HTTPS cloud entry point. The Windows local server is separate."""
import argparse
from collections import deque
from contextlib import contextmanager
import errno
import getpass
import hashlib
import hmac
from http.cookies import SimpleCookie
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import signal
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit

import cloud_legacy as legacy
from access_log import event as log_event
from cloud_backup import backup, file_hash, import_archive, maintain_backups, verified_backup
from cloud_store import CloudStore, encode, stamp
from cloud_transport import DEFAULT_PORT, http_origin, ip_literal, server_url, source_allowed, tailnet_address

SESSION_AGE=7*24*3600
PASSWORD_ROUNDS=600_000
ROOT=legacy.ROOT


def read_config(path):
    config=json.loads(Path(path).expanduser().read_text(encoding='utf-8'))
    config['bind']=os.getenv('EN_CLOUD_BIND',config.get('bind','127.0.0.1'))
    address=ip_literal(config['bind'])
    if address is None or not(address.is_loopback or tailnet_address(address)):
        raise ValueError('클라우드 서버는 루프백 또는 Tailscale 주소에만 바인드할 수 있습니다.')
    default_origin=http_origin(address,int(config.get('port',DEFAULT_PORT)))
    config['origin']=server_url(os.getenv('EN_CLOUD_ORIGIN',config.get('origin',default_origin)))
    origin=urlsplit(config['origin'])
    origin_port=origin.port or (443 if origin.scheme=='https' else 80)
    config['port']=int(config.get('port',origin_port))
    if not 1<=config['port']<=65535:
        raise ValueError('서버 포트는 1~65535 사이여야 합니다.')
    if config.get('tailscale_proxy') is True:
        # Serve forwards raw TCP from the tailnet to IPv4 loopback.
        # Only explicit proxy mode permits different bind and public origins.
        proxy_host=ip_literal(origin.hostname)
        if (address!=ipaddress.ip_address('127.0.0.1') or origin.scheme!='http'
                or proxy_host is None or not tailnet_address(proxy_host)
                or config['port']!=origin_port):
            raise ValueError('Tailscale Serve는 127.0.0.1과 Tailscale HTTP 주소 및 동일 포트가 필요합니다.')
    elif origin.scheme=='http' and (config['port']!=origin_port or (
            not(address.is_loopback and origin.hostname=='localhost') and ip_literal(origin.hostname)!=address)):
        raise ValueError('HTTP 접속 주소의 IP와 포트가 바인드 설정과 일치해야 합니다.')
    if origin.scheme=='https' and not(config.get('cert') and config.get('key')):
        raise ValueError('TLS 인증서와 키를 설정하세요.')
    config['data_dir']=str(Path(config.get('data_dir','~/EngineeringNote-data')).expanduser().resolve())
    if Path(config['data_dir']).is_relative_to(ROOT):
        raise ValueError('클라우드 데이터는 프로그램 폴더 밖에 저장하세요.')
    config.setdefault('backup_dir',str(Path(config['data_dir'])/'backups'))
    return config


def make_password(root):
    password=getpass.getpass('새 비밀번호 (12자 이상): ')
    if len(password)<12 or password!=getpass.getpass('다시 입력: '):
        raise ValueError('비밀번호 길이 또는 확인 오류')
    salt=secrets.token_bytes(24)
    digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,PASSWORD_ROUNDS)
    legacy.atomic(root/'password.json',encode({'salt':salt.hex(),'hash':digest.hex()}).encode())
    if os.name!='nt':
        (root/'password.json').chmod(0o600)


def load_token(root):
    path=root/'token.txt'
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f: f.write(secrets.token_hex(32)+'\n')
    except FileExistsError: pass
    token=path.read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'[a-f0-9]{64}',token): raise ValueError('token.txt format error')
    return token

def digest_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def app_sources():
    html=(ROOT/'cloud_app.html').read_text(encoding='utf-8')
    html,n=re.subn(r'<script>window\.EN_TOKEN=.*?</script>','',html,count=1,flags=re.S)
    marker='<script>\n\'use strict\';'
    start=html.find(marker)
    if start<0:
        start=html.index('<script>\nconst $=')
    e=html.index('</script>',start)
    if n!=1:
        raise ValueError('기존 앱 시작 지점을 찾지 못했습니다.')
    core=html[start+len('<script>'):e]
    tail=html[e+len('</script>'):].replace('<script src="/app-extra.js"></script>','')
    shell=html[:start]+'<script src="/cloud.js" defer></script>'+tail
    return shell.encode(),core.encode()


# A same-origin form POST must include Origin even with the global no-referrer default.
LOGIN='''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="referrer" content="same-origin"><meta name="viewport" content="width=device-width, initial-scale=1"><title>EngineeringNote 개인 서버</title><main style="max-width:30rem;margin:12vh auto;padding:1rem;font:1rem system-ui"><h1>EngineeringNote 개인 서버</h1><form method="post" action="/auth/login"><label>인증 키 또는 기존 비밀번호 <input type="password" name="password" autocomplete="current-password" required maxlength="256"></label> <button>로그인</button></form><p id="login-error" role="alert"></p><script src="/cloud-login.js" defer></script></main></html>'''


class CloudHTTP(legacy.ThreadingHTTPServer):
    def __init__(self,config,store):
        address=ipaddress.ip_address(config['bind'])
        if address.version==6:
            self.address_family=socket.AF_INET6
        super().__init__((config['bind'],int(config['port'])),CloudHandler)
        self.config=config
        self.store=store
        self.shell,self.core=app_sources()
        self.secure=config['origin'].startswith('https://')
        self.listener=address
        self.cookie_name='engineering_session' if self.secure else 'engineering_session_http'
        self.host=urlsplit(config['origin']).netloc
        self.started=time.monotonic()
        self.errors=deque(maxlen=20)
        self.attempts={}
        self.auth_lock=threading.Lock()
        self.backup_lock=threading.Lock()
        self.backup_status={}
        self.retire=threading.Event()
        self.password_path=legacy.DATA/'password.json'
        self.token=load_token(legacy.DATA)
        if self.password_path.exists(): json.loads(self.password_path.read_text(encoding='utf-8'))
        self.tls=None
        if self.secure:
            context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version=ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(Path(config['cert']).expanduser(),Path(config['key']).expanduser())
            self.tls=context

    def get_request(self):
        connection,address=super().get_request()
        if self.tls:
            connection=self.tls.wrap_socket(connection,server_side=True,do_handshake_on_connect=False)
        return connection,address

    def session_id(self,token):
        return digest_token(token if self.secure else 'http:'+token)

    def run_backup(self):
        with self.backup_lock:
            try:
                target=maintain_backups(self.store,legacy.DATA,self.config)
                fingerprint=(target.name,target.stat().st_mtime_ns)
                if getattr(self,'_last_logged_backup',None)!=fingerprint:
                    log_event('자동 백업 확인 완료'); self._last_logged_backup=fingerprint
                self.backup_status={'at':stamp(),'ok':True,'file':target.name}
            except Exception as err:
                self.backup_status={'at':stamp(),'ok':False,'type':'저장 공간 부족' if getattr(err,'errno',None)==errno.ENOSPC else type(err).__name__}
                self.errors.append(self.backup_status)
                log_event('백업 실패: '+type(err).__name__)

    def manual_backup(self):
        with self.backup_lock:
            try:
                name='manual-'+secrets.token_hex(8)+'.zip'
                target=Path(self.config['backup_dir']).expanduser()/name
                verified_backup(target,lambda path:backup(path,self.store,legacy.DATA))
                self.backup_status={'at':stamp(),'ok':True,'file':name}
                log_event('수동 백업 완료')
            except Exception as err:
                self.backup_status={'at':stamp(),'ok':False,'type':'저장 공간 부족' if getattr(err,'errno',None)==errno.ENOSPC else type(err).__name__}
                self.errors.append(self.backup_status)
                log_event('백업 실패: '+type(err).__name__)
        return self.backup_status

    def update_check(self):
        root=Path(os.getenv('EN_CLOUD_REPO',str(ROOT)))
        branch=self.config.get('update_ref','main')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._/-]{0,99}',branch):
            raise ValueError('업데이트 브랜치 설정 오류')
        result=subprocess.run(['git','-C',str(root),'ls-remote','--exit-code','origin','refs/heads/'+branch],
                              timeout=20,capture_output=True,text=True,env={**os.environ,'GIT_TERMINAL_PROMPT':'0'})
        commit=result.stdout.split(maxsplit=1)[0] if result.returncode==0 and result.stdout else ''
        if not re.fullmatch(r'[0-9a-f]{40,64}',commit):
            raise HTTPError(502,'GitHub 업데이트를 확인하지 못했습니다.')
        info={'at':stamp(),'state':'업데이트 확인됨','release':commit,'branch':branch}
        legacy.atomic(legacy.DATA/'update-status.json',encode(info).encode())
        return info

    def backup_loop(self):
        while not self.retire.is_set():
            self.run_backup()
            self.retire.wait(max(60,int(self.config.get('backup_check_seconds',3600))))


class CloudHandler(legacy.Handler):
    def setup(self):
        self.request.settimeout(25)
        super().setup()

    def end_headers(self):
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        super().end_headers()

    def fail(self,err):
        code=err.status if isinstance(err,HTTPError) else (400 if isinstance(err,(AssertionError,KeyError,TypeError,ValueError)) else 500)
        if code>=500:
            self.server.errors.append({'at':stamp(),'type':type(err).__name__})
        message=str(err) if isinstance(err,(HTTPError,ValueError,AssertionError)) and code<500 else '요청을 처리하지 못했습니다.'
        try:
            self.send({'error':message},code=code)
        except OSError:
            pass

    def host_guard(self):
        if not source_allowed(self.server.listener,self.client_address[0],self.server.secure):
            raise HTTPError(403,'개인 서버 주소를 확인하세요.')

    def origin_guard(self):
        if self.headers.get_all('Origin')!=[self.server.config['origin']]:
            raise HTTPError(403,'요청 출처가 일치하지 않습니다.')

    def bearer(self):
        return hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+self.server.token).encode())

    def guard(self,write=False):
        self.host_guard()
        if self.bearer():
            self.session={'id':None,'csrf':''}
            if write and (legacy.DATA/'update-maintenance').exists():
                raise HTTPError(503,'서버 업데이트 중입니다.')
            return
        if self.headers.get('Authorization'): raise HTTPError(401,'인증 키가 올바르지 않습니다.')
        if not hasattr(self,'session'):
            cookies=SimpleCookie(self.headers.get('Cookie',''))
            cookie=cookies.get(self.server.cookie_name)
            with self.server.store.connection() as db:
                self.session=db.execute('SELECT * FROM sessions WHERE id=? AND expires>?',(
                    self.server.session_id(cookie.value) if cookie else '',int(time.time()))).fetchone()
        if not self.session:
            raise HTTPError(401,'로그인이 필요합니다.')
        if self.session['csrf']=='bearer-media':
            if write or urlsplit(self.path).path not in ('/','/original','/capture','/render','/logs','/backup') or self.headers.get('Sec-Fetch-Site')=='cross-site':
                raise HTTPError(401,'Bearer 인증이 필요합니다.')
        elif self.headers.get_all('Host')!=[self.server.host]:
            raise HTTPError(403,'기존 비밀번호 세션의 접속 주소를 확인하세요.')
        if write:
            self.origin_guard()
            if not hmac.compare_digest(self.headers.get('X-Local-Token',''),self.session['csrf']):
                raise HTTPError(403,'요청 토큰이 올바르지 않습니다.')
            if (legacy.DATA/'update-maintenance').exists():
                raise HTTPError(503,'서버 업데이트 중입니다. 기기 초안은 재연결 후 전송됩니다.')

    def redirect(self,target,cookie=None):
        self.send_response(303)
        self.send_header('Location',target)
        self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length','0')
        if cookie:
            self.send_header('Set-Cookie',cookie+('; Secure' if self.server.secure else ''))
        self.end_headers()

    def login(self):
        bearer=self.bearer()
        if not self.headers.get('Authorization'):
            self.origin_guard()
            if self.headers.get_all('Host')!=[self.server.host]: raise HTTPError(403,'기존 비밀번호 로그인 주소를 확인하세요.')
        now=time.monotonic()
        with self.server.auth_lock:
            self.server.attempts={k:v for k,v in self.server.attempts.items() if now-v[0]<300}
            peer=self.client_address[0]
            started,count=self.server.attempts.get(peer,(now,0))
            if count>=8:
                raise HTTPError(429,'로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.')
            self.server.attempts[peer]=(started,count+1)
        if not bearer:
            if self.headers.get('Authorization') or not self.server.password_path.exists():
                raise HTTPError(401,'인증 키가 올바르지 않습니다.')
            password=parse_qs(self.body().decode(),max_num_fields=4).get('password',[''])[0]
            record=json.loads(self.server.password_path.read_text(encoding='utf-8'))
            candidate=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(record['salt']),PASSWORD_ROUNDS).hex()
            if not hmac.compare_digest(candidate,record['hash']):
                raise HTTPError(401,'비밀번호가 올바르지 않습니다.')
        with self.server.auth_lock:
            self.server.attempts.pop(peer,None)
        token=secrets.token_urlsafe(32)
        with self.server.store.connection(True) as db:
            db.execute('DELETE FROM sessions WHERE expires<=?',(int(time.time()),))
            db.execute('INSERT INTO sessions VALUES(?,?,?)',(self.server.session_id(token),'bearer-media' if bearer else secrets.token_urlsafe(32),int(time.time())+SESSION_AGE))
        self.redirect('/',f'{self.server.cookie_name}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_AGE}')

    def size(self,limit):
        length=int(self.headers.get('Content-Length','0'))
        if not 0<length<=limit:
            raise HTTPError(413,'업로드 크기 제한 초과')
        return length

    def body(self):
        path=urlsplit(self.path).path
        limit={'/auth/login':4096,'/paste-image':20*1024**2,'/sync':24*1024**2}.get(path,8*1024**2)
        size=self.size(limit)
        raw=self.rfile.read(size)
        if len(raw)!=size:
            raise HTTPError(400,'요청 데이터가 끝까지 전달되지 않았습니다.')
        return raw

    @contextmanager
    def upload(self,limit):
        remaining=self.size(limit)
        with tempfile.NamedTemporaryFile(dir=legacy.DATA,delete=False) as stream:
            path=Path(stream.name)
            try:
                while remaining:
                    raw=self.rfile.read(min(remaining,1024**2))
                    if not raw:
                        raise ValueError('파일 전송이 중단됐습니다.')
                    stream.write(raw);remaining-=len(raw)
                stream.close()
                yield path
            finally:
                stream.close();path.unlink(missing_ok=True)

    def stream(self,path,mime,name=None):
        with path.open('rb') as stream:
            self.send_response(200)
            self.send_header('Content-Type',mime)
            self.send_header('Content-Length',str(os.fstat(stream.fileno()).st_size))
            self.send_header('Cache-Control','no-store')
            if name:
                self.send_header('Content-Disposition',f'attachment; filename="{name}"')
            self.end_headers()
            shutil.copyfileobj(stream,self.wfile,1024**2)

    def do_GET(self):
        path=urlsplit(self.path).path
        try:
            self.host_guard()
            if path=='/login':
                self.send(LOGIN.encode(),'text/html; charset=utf-8');return
            if path in ('/cloud.js','/cloud-sw.js','/cloud-login.js','/app-extra.js'):
                self.send((ROOT/('cloud-app-extra.js' if path=='/app-extra.js' else path[1:])).read_bytes(),'text/javascript; charset=utf-8');return
            if path=='/cloud-core.js':
                self.send(self.server.core,'text/javascript; charset=utf-8');return
            if path=='/cloud-shell':
                self.send(self.server.shell,'text/html; charset=utf-8');return
            try:
                self.guard()
            except HTTPError as err:
                if path=='/' and err.status==401:
                    self.redirect('/login');return
                raise
            query=parse_qs(urlsplit(self.path).query)
            get=lambda key,default=None:query.get(key,[default])[0]
            store=self.server.store
            if path=='/':
                self.send(self.server.shell,'text/html; charset=utf-8')
            elif path=='/sync/session':
                self.send({'csrf':self.session['csrf'],'version':legacy.VERSION})
            elif path=='/sync':
                since=get('since')
                snapshot=get('snapshot')
                self.send(store.feed(int(since) if since is not None else None,get('client'),'1'==get('pending'),
                                     paged='1'==get('paged'),snapshot=json.loads(snapshot) if snapshot is not None else None))
            elif path=='/state':
                self.send({'state':store.state()})
            elif path=='/sync/history':
                self.send(store.history(get('kind','note'),legacy.ident(get('id'))))
            elif path=='/sync/conflict':
                self.send(store.compare_conflict(legacy.ident(get('id'))))
            elif path=='/sync/admin':
                self.admin()
            elif path=='/original':
                self.stream(legacy.pdfpath(get('id')),'application/pdf')
            elif path=='/backup':
                with tempfile.TemporaryDirectory(dir=legacy.DATA) as temp:
                    zip_path=Path(temp)/'backup.zip'
                    backup(zip_path,store,legacy.DATA)
                    self.stream(zip_path,'application/zip','EngineeringNote-backup.zip')
            else:
                super().do_GET()
        except Exception as err:
            self.fail(err)

    def admin(self):
        config=self.server.config
        with self.server.store.connection() as db:
            clients=[dict(r) for r in db.execute("SELECT substr(id,1,8) AS client,touched,pending FROM clients WHERE julianday('now')-julianday(touched)<120.0/86400 ORDER BY touched DESC")]
            notes=db.execute("SELECT count(*) FROM entities WHERE kind='note' AND value IS NOT NULL").fetchone()[0]
        disk=shutil.disk_usage(legacy.DATA)
        update=legacy.DATA/'update-status.json'
        self.send(dict(version=legacy.VERSION,uptime=int(time.monotonic()-self.server.started),clients=clients,notes=notes,
                       pdfs=sum(1 for _ in (legacy.DATA/'pdf').glob('*.pdf')),free_bytes=disk.free,total_bytes=disk.total,
                       backup=self.server.backup_status,errors=list(self.server.errors),
                       update=json.loads(update.read_text(encoding='utf-8')) if update.is_file() else {'state':'확인 전'}))

    def do_POST(self):
        path=urlsplit(self.path).path
        try:
            self.host_guard()
            if path=='/auth/login':
                self.login();return
            self.guard(True)
            store=self.server.store
            if path=='/auth/logout':
                with store.connection(True) as db:
                    cookies=SimpleCookie(self.headers.get('Cookie',''))
                    cookie=cookies.get(self.server.cookie_name)
                    if cookie: db.execute('DELETE FROM sessions WHERE id=?',(self.server.session_id(cookie.value),))
                    elif self.session['id']: db.execute('DELETE FROM sessions WHERE id=?',(self.session['id'],))
                self.send({'ok':True})
            elif path=='/state':
                raise HTTPError(409,'클라우드 서버는 버전이 있는 동기화 요청만 허용합니다.')
            elif path=='/sync':
                a=self.obj()
                with legacy.LOCK:
                    result=store.sync(a['client'],a['ops'],a.get('pending'))
                self.send({'results':result})
            elif path=='/sync/recover':
                a=self.obj()
                with legacy.LOCK:
                    item=store.recover(a.get('kind','note'),legacy.ident(a['id']),int(a['seq']))
                self.send(item)
            elif path=='/sync/backup':
                self.send(self.server.manual_backup())
            elif path=='/sync/update-check':
                self.send(self.server.update_check())
            elif path in ('/restore','/sync/import'):
                with self.upload(int(self.server.config.get('max_archive_mib',1024))*1024**2) as archive:
                    with legacy.LOCK:
                        folder=Path(self.server.config['backup_dir']).expanduser()
                        verified_backup(folder/('before-import-'+secrets.token_hex(8)+'.zip'),lambda target:backup(target,store,legacy.DATA))
                        result=import_archive(archive,store,legacy.DATA,int(self.server.config.get('max_archive_mib',1024))*1024**2)
                self.send({'ok':True,**result})
            elif path=='/upload':
                with self.upload(legacy.MAX_UPLOAD) as pdf:
                    digest=file_hash(pdf);target=legacy.pdfpath(digest)
                    with legacy.PDF_LOCK,legacy.openpdf(pdf) as document:
                        pages=len(document)
                    with legacy.LOCK:
                        if not target.exists():
                            pdf.replace(target)
                self.send({'id':digest,'pages':pages})
            elif path=='/export-lecture':
                a=self.obj(); note_id=legacy.ident(a['note_id'])
                with tempfile.TemporaryDirectory(dir=legacy.DATA) as temp:
                    target=Path(temp)/'lecture.zip'
                    with legacy.LOCK:
                        with store.connection() as db:
                            item=store.get(db,'note',note_id)
                        if not item or item['value'] is None: raise HTTPError(404,'현재 노트를 찾을 수 없습니다.')
                        note=item['value']
                        if ('note_revision' in a and a['note_revision']!=item['revision']) or a.get('note_html')!=note.get('html',''):
                            raise HTTPError(409,'다른 기기에서 노트가 변경되었습니다. 다시 내보내세요.')
                        import zipfile
                        with zipfile.ZipFile(target,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
                            legacy.write_lecture_zip(z,note,a['exports'])
                    self.stream(target,'application/zip','EngineeringNote-lecture.zip')
            elif path=='/log':
                self.save_log(self.obj())
            else:
                super().do_POST()
        except Exception as err:
            self.fail(err)

    def save_log(self,a):
        path=legacy.DATA/'logs'/(legacy.ident(a['session'])+'.jsonl')
        rows=a['events']
        if not isinstance(rows,list) or len(rows)>1000:
            raise ValueError('기록 개수 제한')
        incoming=[(legacy.ident(row['id']),encode(row).encode()+b'\n') for row in rows]
        with legacy.LOCK:
            known=set()
            if path.exists():
                with path.open('rb') as src:
                    for line in src:
                        if line.strip():
                            known.add(json.loads(line).get('id'))
            with path.open('ab') as stream:
                for key,row in incoming:
                    if key not in known:
                        stream.write(row);known.add(key)
                stream.flush();os.fsync(stream.fileno())
        self.send({'ok':True})


class HTTPError(Exception):
    def __init__(self,status,message):
        self.status=status
        super().__init__(message)


def main(argv=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--config',default=os.getenv('EN_CLOUD_CONFIG','~/.config/engineeringnote/config.json'))
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument('--set-password',action='store_true')
    actions.add_argument('--check',action='store_true')
    actions.add_argument('--backup',type=Path)
    args=parser.parse_args(argv)
    if os.name!='nt':
        os.umask(0o077)
    config=read_config(args.config)
    legacy.configure_data(config['data_dir'])
    store=CloudStore(legacy.DATA/'cloud.sqlite3')
    if args.set_password:
        make_password(legacy.DATA)
        with store.connection(True) as db:
            db.execute('DELETE FROM sessions')
        return
    store.import_initial(legacy.state())
    if args.backup:
        verified_backup(args.backup.expanduser(),lambda target:backup(target,store,legacy.DATA));return
    if args.check:
        app_sources()
        with store.connection() as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise ValueError('SQLite 무결성 검사 실패')
        print('클라우드 데이터와 앱 구조 확인 완료');return
    http=CloudHTTP(config,store)
    print(f'EngineeringNote Cloud v{legacy.VERSION}\nURL: {config["origin"]}\nData: {legacy.DATA}\nToken file: {legacy.DATA / "token.txt"}\nCtrl+C to stop.',flush=True)
    if config.get('automatic_backup',True):
        threading.Thread(target=http.backup_loop,daemon=True).start()
    try:
        http.serve_forever()
    finally:
        http.retire.set();http.server_close()


if __name__=='__main__':
    def terminate(signum,frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,terminate)
    main()
