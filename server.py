from __future__ import annotations
import argparse, hashlib, hmac, io, ipaddress, json, os, re, secrets, sys, tempfile, threading, time, webbrowser, zipfile
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import pymupdf as fitz

ROOT=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(); parser.add_argument('--host',default='127.0.0.1'); parser.add_argument('--port',type=int,default=8764); parser.add_argument('--data',type=Path,default=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'EngineeringNote-v0.1'); parser.add_argument('--no-browser',action='store_true'); parser.add_argument('--open-browser',action='store_true'); parser.add_argument('--public-origin',action='append',default=[]); args=parser.parse_args()
DATA=args.data.resolve(); DATA.mkdir(parents=True,exist_ok=True,mode=0o700)
for folder in ('pdf','captures','logs'): (DATA/folder).mkdir(exist_ok=True)
LOCK=threading.RLock(); PDF_LOCK=threading.RLock(); HEX=re.compile(r'^[a-f0-9]{64}$'); ID=re.compile(r'^[A-Za-z0-9_-]{1,100}$')

def load_token(directory):
    path=directory/'token.txt'
    try:
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w') as f: f.write(secrets.token_hex(32)+'\n')
    except FileExistsError: pass
    token=path.read_text(encoding='utf-8').strip()
    if not HEX.fullmatch(token): raise ValueError('token.txt must contain 64 lowercase hexadecimal characters')
    return token

TOKEN=load_token(DATA)
COOKIE='engineeringnote_session'
def signature(value):
    return hmac.new(TOKEN.encode(),value.encode(),hashlib.sha256).hexdigest()
def new_session():
    value=secrets.token_hex(32)
    return value+'.'+signature('session:'+value)
def valid_session(value):
    if not re.fullmatch(r'[a-f0-9]{64}\.[a-f0-9]{64}',value): return False
    nonce,mac=value.split('.')
    return hmac.compare_digest(mac,signature('session:'+nonce))
def csrf_token(session):
    return signature('csrf:'+session)
def revision():
    path=DATA/'notes.json'
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else 'empty'

def public_origin(value):
    u=urlparse(value)
    if u.scheme not in ('http','https') or not u.hostname or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:
        raise argparse.ArgumentTypeError('Use an origin such as https://device.example.ts.net:8443')
    try: port=u.port
    except ValueError as e: raise argparse.ArgumentTypeError(str(e))
    authority=u.hostname.lower()
    if ':' in authority: authority='['+authority+']'
    if port and port!=(443 if u.scheme=='https' else 80): authority+=':'+str(port)
    return u.scheme+'://'+authority

args.public_origin=[public_origin(v) for v in args.public_origin]

def origins():
    local={f'http://127.0.0.1:{args.port}',f'http://localhost:{args.port}'}
    if args.host not in ('127.0.0.1','localhost','0.0.0.0'):
        local.add(f'http://{args.host}:{args.port}')
    return local|set(args.public_origin)

def trusted_origin(value):
    if value in origins(): return True
    # Direct access on a Tailscale IPv4 address when binding all interfaces.
    if args.host=='0.0.0.0':
        try:
            u=urlparse(value)
            return (u.scheme=='http' and u.port==args.port and not u.username and not u.password
                    and not u.path and not u.query and not u.fragment
                    and ipaddress.ip_address(u.hostname) in ipaddress.ip_network('100.64.0.0/10'))
        except (ValueError,TypeError): pass
    return False

LOGIN_HTML='''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>EngineeringNote 로그인</title><style>body{font:16px system-ui;max-width:420px;margin:12vh auto;padding:20px}form{display:grid;gap:12px}input,button{font:inherit;padding:12px}small{color:#666}</style><h1>EngineeringNote</h1><p>서버의 token.txt 인증 키를 입력하세요.</p><form method="post" action="/login"><input type="password" name="token" aria-label="인증 키" required minlength="64" maxlength="64" autocomplete="current-password"><button type="submit">접속</button></form><small>개인 기기에서만 접속하세요. 인증 키를 공유하지 마세요.</small></html>'''
class AuthError(Exception): pass
class ConflictError(Exception): pass
MAX_UPLOAD=350*1024*1024
ACTIVE_TABS={}
LOG_IDS={}
BACKUP_KEEP=7
BACKUP_INTERVAL=24*60*60

def write_full_zip(z):
    for p in [DATA/'notes.json',*DATA.glob('pdf/*.pdf'),*DATA.glob('captures/*.png'),*DATA.glob('logs/*.jsonl')]:
        if p.is_file():
            method=zipfile.ZIP_STORED if p.suffix in ('.pdf','.png') else zipfile.ZIP_DEFLATED
            z.write(p,p.relative_to(DATA).as_posix(),compress_type=method,compresslevel=3)

def automatic_backup(force=False):
    directory=DATA/'auto-backups'
    with LOCK:
        if not (DATA/'notes.json').is_file(): return None
        directory.mkdir(exist_ok=True,mode=0o700)
        existing=sorted(directory.glob('backup-*.zip'),key=lambda p:p.stat().st_mtime,reverse=True)
        if not force and existing and time.time()-existing[0].stat().st_mtime<BACKUP_INTERVAL: return existing[0]
        fd,tmp=tempfile.mkstemp(dir=directory,suffix='.tmp')
        try:
            with os.fdopen(fd,'wb') as f:
                with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z: write_full_zip(z)
                f.flush(); os.fsync(f.fileno())
            target=directory/('backup-'+time.strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'.zip')
            os.replace(tmp,target)
            for old in existing[BACKUP_KEEP-1:]: old.unlink()
            return target
        finally:
            if os.path.exists(tmp): os.unlink(tmp)

def health(client):
    with LOCK:
        t=time.monotonic()
        for key,seen in list(ACTIVE_TABS.items()):
            if t-seen>45: del ACTIVE_TABS[key]
        if ID.fullmatch(client): ACTIVE_TABS[client]=t
        backups=list((DATA/'auto-backups').glob('backup-*.zip'))
        last=max((p.stat().st_mtime for p in backups),default=0)
        return {'revision':revision(),'active_tabs':len(ACTIVE_TABS),'last_backup':time.strftime('%Y-%m-%d %H:%M',time.localtime(last)) if last else None}

def atomic(path,raw):
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(raw); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
def state():
    p=DATA/'notes.json'; return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None
def ident(s,pattern=ID):
    if not isinstance(s,str) or not pattern.fullmatch(s): raise ValueError('잘못된 식별자')
    return s
def pdfpath(s): return DATA/'pdf'/(ident(s,HEX)+'.pdf')
def rect_norm(p,r):
    r=fitz.Rect(r)*p.rotation_matrix; b=p.rect
    return [(r.x0-b.x0)/b.width,(r.y0-b.y0)/b.height,(r.x1-b.x0)/b.width,(r.y1-b.y0)/b.height]
def norm_rect(p,r,unrotate=False):
    x0,y0,x1,y1=[max(0,min(1,float(v))) for v in r]; b=p.rect
    r=fitz.Rect(min(x0,x1)*b.width+b.x0,min(y0,y1)*b.height+b.y0,max(x0,x1)*b.width+b.x0,max(y0,y1)*b.height+b.y0)
    return r*p.derotation_matrix if unrotate else r
def norm_point(p,x,y):
    b=p.rect; return fitz.Point(float(x)*b.width+b.x0,float(y)*b.height+b.y0)*p.derotation_matrix
def page_at(doc,n):
    n=int(n); assert 1<=n<=len(doc),'페이지 범위 오류'; return doc[n-1]
def openpdf(path):
    d=fitz.open(path)
    if d.needs_pass: d.close(); raise ValueError('암호가 설정된 PDF는 지원하지 않습니다.')
    if not d.is_pdf or not len(d): d.close(); raise ValueError('PDF가 비어 있거나 올바르지 않습니다.')
    return d

def annotated_pdf(path,annotations):
    with openpdf(path) as d:
        for a in annotations:
            p=page_at(d,a['page']); t=a['type']; r=a['rect']; rgb=a.get('color','#2563eb'); c=tuple(int(rgb[i:i+2],16)/255 for i in (1,3,5)) if re.fullmatch(r'#[0-9a-fA-F]{6}',rgb) else (0.15,0.4,0.8)
            box=norm_rect(p,r,True); width=1.5
            if t=='circle': an=p.add_circle_annot(box)
            elif t=='arrow':
                an=p.add_line_annot(norm_point(p,r[0],r[1]),norm_point(p,r[2],r[3])); an.set_line_ends(fitz.PDF_ANNOT_LE_NONE,fitz.PDF_ANNOT_LE_CLOSED_ARROW)
            elif t=='underline': an=p.add_line_annot(norm_point(p,min(r[0],r[2]),max(r[1],r[3])),norm_point(p,max(r[0],r[2]),max(r[1],r[3])))
            elif t=='highlight': an=p.add_rect_annot(box); an.set_colors(stroke=c,fill=c); an.set_opacity(.25); an.set_border(width=0); an.update()
            elif t=='point': an=None
            else: an=p.add_rect_annot(box)
            if an and t!='highlight': an.set_colors(stroke=c); an.set_border(width=width); an.update()
            if a.get('linked'):
                pos=norm_point(p,min(r[0],r[2]),min(r[1],r[3])); p.insert_text(pos+fitz.Point(2,10),str(a.get('num','')),fontsize=10,color=c,rotate=p.rotation)
        return d.tobytes(garbage=3,deflate=True)

class LectureImages(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids=set()
    def handle_starttag(self,tag,attrs):
        if tag!='img': return
        src=dict(attrs).get('src') or ''
        match=re.fullmatch(r'/capture\?id=([a-f0-9]{64})',src)
        if match: self.ids.add(match.group(1))

def lecture_pdf_name(name):
    # Numbered filenames avoid collisions, Windows reserved names and ZIP traversal.
    name=re.sub(r'\.pdf$','',str(name or 'lecture'),flags=re.I)
    name=re.sub(r'[\\/:*?"<>|\x00-\x1f]','_',name).strip(' .')[:60].rstrip(' .')
    return name or 'lecture'

LECTURE_EVENT_LABELS={
    'lecture_start':'강의 시작','lecture_end':'강의 종료','lecture_resume':'강의 재개',
    'page_view':'페이지 이동','pdf_switch':'PDF 전환','pdf_open':'PDF 열기',
    'note_edit':'필기 수정','annotation_add':'주석 추가','annotation_delete':'주석 삭제',
    'annotation_importance':'중요 표시','note_reference':'필기 연결','page_tag':'페이지 태그',
    'image_paste':'사진 붙여넣기','app_close':'앱 닫기','history_change':'실행 취소/다시 실행',
    'internal_reference':'필기 내부 설명 연결',
}
def lecture_log_text(row):
    seconds=max(0,int(row.get('elapsed_ms',0) or 0)//1000)
    clock=f'{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}'
    kind=row.get('type','')
    delta=row.get('text_delta') or {}
    content=delta.get('inserted') or (row.get('latex_delta') or {}).get('inserted')
    if not content:
        content=(f"{row.get('number','')} · {row.get('source_text','')}" if kind=='internal_reference' else row.get('pdf_name')) or ''
    if delta.get('removed'): content+=f" [삭제: {delta['removed']}]"
    page=f"p.{row['page']}" if row.get('page') else '-'
    return f"{clock} | {page} | {LECTURE_EVENT_LABELS.get(kind,kind)} | {content}"

def write_lecture_zip(z,note,exports):
    # Only the selected note's attachments and sessions are in scope.
    for key,name in (('html','note.html'),('tex','note.tex'),('text','note.txt')):
        if not isinstance(exports.get(key),str): raise ValueError('필기 내보내기 형식 오류')
        z.writestr(name,exports[key].encode('utf-8'))
    images=LectureImages(); images.feed(note.get('html') or ''); images.close()
    for index,p in enumerate(note.get('pdfs') or [],1):
        source=pdfpath(p['id'])
        stem=f"{index:02d}-{lecture_pdf_name(p.get('name'))}"
        z.write(source,f'pdf/{stem}-original.pdf',compress_type=zipfile.ZIP_STORED)
        marks=p.get('marks') or []
        with PDF_LOCK: annotated=annotated_pdf(source,marks)
        z.writestr(f'pdf/{stem}-annotated.pdf',annotated,compress_type=zipfile.ZIP_STORED)
        for mark in marks:
            if mark.get('capture'): images.ids.add(ident(mark['capture'],HEX))
    for key in sorted(images.ids):
        z.write(DATA/'captures'/(key+'.png'),f'captures/{key}.png',compress_type=zipfile.ZIP_STORED)
    for index,lecture in enumerate(note.get('lectures') or [],1):
        sid=ident(lecture['id']); source=DATA/'logs'/(sid+'.jsonl')
        if not source.is_file(): continue
        stem=f'logs/{index:02d}-lecture-{sid}'
        with source.open(encoding='utf-8') as f, z.open(stem+'.jsonl','w') as out:
            for line in f:
                if not line.strip(): continue
                row=json.loads(line)
                if row.get('note_id')==note['id']:
                    out.write((line.rstrip('\r\n')+'\n').encode('utf-8'))
        with source.open(encoding='utf-8') as f, z.open(stem+'.txt','w') as out:
            for line in f:
                if not line.strip(): continue
                row=json.loads(line)
                if row.get('note_id')==note['id']:
                    out.write((lecture_log_text(row)+'\n').encode('utf-8'))

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup(); self.connection.settimeout(120)
    def log_message(self,*a): pass
    def send(self,raw,kind='application/json',code=200):
        if isinstance(raw,(dict,list)) or raw is None: raw=json.dumps(raw,ensure_ascii=False).encode('utf-8')
        self.send_response(code); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.send_header('X-Frame-Options','DENY'); self.end_headers(); self.wfile.write(raw)
    def host_guard(self):
        host=self.headers.get('Host','').lower()
        if not any(urlparse(o).netloc==host for o in origins()) and not trusted_origin('http://'+host):
            raise AuthError('허용되지 않은 서버 주소')
    def session(self):
        try:
            cookies=SimpleCookie(); cookies.load(self.headers.get('Cookie',''))
            value=cookies[COOKIE].value if COOKIE in cookies else ''
            return value if valid_session(value) else ''
        except CookieError: return ''
    def bearer(self):
        return hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+TOKEN).encode())
    def origin_guard(self):
        origin=self.headers.get('Origin')
        if origin:
            if not trusted_origin(origin): raise AuthError('허용되지 않은 요청 출처')
            # A configured reverse proxy may preserve the external Host or replace it with localhost.
            if urlparse(origin).netloc!=self.headers.get('Host','').lower() and not (
                origin in args.public_origin and ipaddress.ip_address(self.client_address[0]).is_loopback):
                raise AuthError('요청 출처가 서버 주소와 일치하지 않습니다.')
        elif self.headers.get('Sec-Fetch-Site') not in (None,'same-origin','none'):
            raise AuthError('다른 사이트 요청은 허용되지 않습니다.')
    def guard(self,write=False):
        self.host_guard()
        if self.bearer(): return
        session=self.session()
        if not session: raise AuthError('인증이 필요합니다.')
        if write:
            self.origin_guard()
            if not hmac.compare_digest(self.headers.get('X-Local-Token','').encode(),csrf_token(session).encode()):
                raise AuthError('잘못된 요청 토큰')
    def check_revision(self):
        if self.headers.get('X-State-Revision')!=revision():
            raise ConflictError('다른 기기에서 노트가 변경되었습니다. 현재 필기를 복사해 보관한 후 새로고침하세요.')
    def redirect_session(self,value,clear=False):
        self.send_response(303); self.send_header('Location','/')
        cookie=f'{COOKIE}={value}; Path=/; HttpOnly; SameSite=Strict'
        if clear: cookie+='; Max-Age=0'
        if self.headers.get('Origin','').startswith('https://'): cookie+='; Secure'
        self.send_header('Set-Cookie',cookie); self.send_header('Cache-Control','no-store')
        self.send_header('Content-Length','0'); self.end_headers()
    def login(self):
        self.host_guard(); self.origin_guard()
        if not self.headers.get('Origin'): raise AuthError('브라우저 로그인 페이지를 사용하세요.')
        n=int(self.headers.get('Content-Length','0'))
        if not 0<n<=1024: raise AuthError('잘못된 로그인 요청')
        token=parse_qs(self.rfile.read(n).decode('utf-8')).get('token',[''])[0]
        if not hmac.compare_digest(token.encode(),TOKEN.encode()):
            time.sleep(.5)
            self.send(LOGIN_HTML.replace('<form','<p role="alert">인증 키가 올바르지 않습니다.</p><form').encode(),'text/html; charset=utf-8',401)
            return
        self.redirect_session(new_session())
    def body(self):
        n=int(self.headers.get('Content-Length','0')); assert 0<=n<=MAX_UPLOAD,'파일 크기 제한 초과'; return self.rfile.read(n)
    def obj(self): return json.loads(self.body())
    def fail(self,e):
        try: self.send({'error':str(e) or type(e).__name__},code=401 if isinstance(e,AuthError) else 409 if isinstance(e,ConflictError) else 400)
        except (BrokenPipeError,ConnectionResetError): pass
    def do_GET(self):
        try:
            self.host_guard(); u=urlparse(self.path); path=u.path; q=parse_qs(u.query); get=lambda k,default=None:q.get(k,[default])[0]
            if path=='/' and not self.session():
                self.send(LOGIN_HTML.encode(),'text/html; charset=utf-8'); return
            self.guard()
            if path=='/':
                html=(ROOT/'app.html').read_text(encoding='utf-8').replace('__LOCAL_TOKEN__',csrf_token(self.session())); self.send(html.encode(),'text/html; charset=utf-8')
            elif path in ('/app-extra.js','/app-state.js'): self.send((ROOT/path[1:]).read_bytes(),'text/javascript; charset=utf-8')
            elif path=='/health': self.send(health(self.headers.get('X-Client-ID','')))
            elif path=='/state':
                with LOCK: self.send({'state':state(),'revision':revision()})
            elif path=='/capture': self.send((DATA/'captures'/(ident(get('id'),HEX)+'.png')).read_bytes(),'image/png')
            elif path=='/original': self.send(pdfpath(get('id')).read_bytes(),'application/pdf')
            elif path=='/logs':
                name=ident(get('session')); f=DATA/'logs'/(name+'.jsonl'); self.send(f.read_bytes() if f.exists() else b'','application/x-ndjson; charset=utf-8')
            elif path in ('/page','/render','/search'):
                with PDF_LOCK,openpdf(pdfpath(get('id'))) as d:
                    if path=='/search':
                        term=get('q','').strip()[:250]; found=[]
                        if term:
                            for p in d:
                                rr=p.search_for(term)
                                if rr: found.append({'page':p.number+1,'rects':[rect_norm(p,r) for r in rr[:100]]})
                                if len(found)>=500: break
                        self.send({'hits':found}); return
                    p=page_at(d,get('p','1'))
                    if path=='/page':
                        words=[{'r':rect_norm(p,w[:4]),'t':w[4]} for w in p.get_text('words')]; self.send({'width':p.rect.width,'height':p.rect.height,'words':words,'rotation':p.rotation})
                    else:
                        scale=min(4,max(.3,float(get('scale','1.5')))); scale=min(scale,4000/max(p.rect.width,p.rect.height)); self.send(p.get_pixmap(matrix=fitz.Matrix(scale,scale),alpha=False).tobytes('png'),'image/png')
            elif path=='/backup':
                with tempfile.TemporaryFile() as f:
                    with LOCK,zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z: write_full_zip(z)
                    size=f.tell(); f.seek(0); self.send_response(200); self.send_header('Content-Type','application/zip'); self.send_header('Content-Disposition','attachment; filename="EngineeringNote-backup.zip"'); self.send_header('Content-Length',str(size)); self.send_header('Cache-Control','no-store'); self.end_headers()
                    while chunk:=f.read(1024*1024): self.wfile.write(chunk)
            else: self.send({'error':'not found'},code=404)
        except Exception as e: self.fail(e)
    def do_POST(self):
        try:
            path=urlparse(self.path).path
            if path=='/login': self.login(); return
            self.guard(True)
            if path=='/logout': self.redirect_session('',clear=True); return
            if path=='/state':
                raw=self.body(); d=json.loads(raw); assert isinstance(d.get('docs'),list),'노트 형식 오류'
                with LOCK:
                    if hashlib.sha256(raw).hexdigest()!=revision():
                        self.check_revision(); atomic(DATA/'notes.json',raw)
                    result={'ok':True,'revision':revision()}
                self.send(result)
            elif path=='/upload':
                raw=self.body(); key=hashlib.sha256(raw).hexdigest(); target=pdfpath(key)
                with PDF_LOCK:
                    with fitz.open(stream=raw,filetype='pdf') as d:
                        if d.needs_pass or not len(d): raise ValueError('암호 PDF 또는 빈 PDF는 지원하지 않습니다.')
                        n=len(d)
                    if not target.exists(): atomic(target,raw)
                self.send({'id':key,'pages':n})
            elif path=='/paste-image':
                raw=self.body(); assert 0<len(raw)<=20*1024*1024,'사진 크기 제한: 20MB'
                # Decode rather than serving arbitrary clipboard bytes as images.
                with PDF_LOCK:
                    pix=fitz.Pixmap(raw)
                    assert pix.width*pix.height<=40_000_000,'사진 해상도 제한: 4천만 픽셀'
                    if pix.colorspace and pix.colorspace.n>3: pix=fitz.Pixmap(fitz.csRGB,pix)
                    png=pix.tobytes('png')
                key=hashlib.sha256(png).hexdigest(); dest=DATA/'captures'/(key+'.png')
                with LOCK:
                    if not dest.exists(): atomic(dest,png)
                self.send({'id':key})
            elif path=='/crop':
                a=self.obj()
                with PDF_LOCK:
                    source=pdfpath(a['id']); annotations=a.get('annotations',[])
                    d=fitz.open(stream=annotated_pdf(source,annotations),filetype='pdf') if annotations else openpdf(source)
                    with d:
                        p=page_at(d,a['page']); clip=norm_rect(p,a['rect']); assert clip.width>1 and clip.height>1,'영역이 너무 작습니다.'; scale=min(3,1800/max(clip.width,clip.height)); raw=p.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=clip,alpha=False).tobytes('png')
                key=hashlib.sha256(raw).hexdigest(); dest=DATA/'captures'/(key+'.png')
                with LOCK:
                    if not dest.exists(): atomic(dest,raw)
                self.send({'id':key})
            elif path=='/log':
                a=self.obj(); sid=ident(a['session']); rows=a['events']; assert isinstance(rows,list) and len(rows)<=1000,'로그 형식 오류'
                with LOCK:
                    target=DATA/'logs'/(sid+'.jsonl')
                    if sid not in LOG_IDS:
                        seen=set()
                        if target.exists():
                            with target.open(encoding='utf-8') as f:
                                for line in f:
                                    try:
                                        old=json.loads(line); key=old.get('id')
                                        if isinstance(key,str): seen.add(key)
                                    except (ValueError,AttributeError): continue
                        LOG_IDS[sid]=seen
                    seen=LOG_IDS[sid]; fresh=set()
                    try:
                        with target.open('a',encoding='utf-8',newline='\n') as f:
                            for row in rows:
                                key=row.get('id')
                                if isinstance(key,str) and (key in seen or key in fresh): continue
                                f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
                                if isinstance(key,str): fresh.add(key)
                            f.flush(); os.fsync(f.fileno())
                        seen.update(fresh)
                    except Exception:
                        LOG_IDS.pop(sid,None); raise
                self.send({'ok':True})
            elif path=='/export-pdf':
                a=self.obj()
                with PDF_LOCK: raw=annotated_pdf(pdfpath(a['id']),a['annotations'])
                self.send(raw,'application/pdf')
            elif path=='/export-lecture':
                a=self.obj(); note_id=ident(a['note_id']); exports=a['exports']
                with tempfile.TemporaryFile() as f:
                    with LOCK:
                        self.check_revision()
                        note=next((d for d in (state() or {}).get('docs',[]) if d.get('id')==note_id),None)
                        if note is None: raise ValueError('현재 노트를 찾을 수 없습니다.')
                        with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
                            write_lecture_zip(z,note,exports)
                    size=f.tell(); f.seek(0)
                    self.send_response(200); self.send_header('Content-Type','application/zip')
                    self.send_header('Content-Disposition','attachment; filename="EngineeringNote-lecture.zip"')
                    self.send_header('Content-Length',str(size)); self.send_header('Cache-Control','no-store'); self.end_headers()
                    while chunk:=f.read(1024*1024): self.wfile.write(chunk)
            elif path=='/restore':
                raw=self.body()
                with LOCK,zipfile.ZipFile(io.BytesIO(raw)) as z:
                    self.check_revision()
                    names=z.namelist(); assert 'notes.json' in names,'notes.json이 없는 백업입니다.'; assert sum(i.file_size for i in z.infolist())<=MAX_UPLOAD*3,'압축 해제 용량 제한 초과'
                    d=json.loads(z.read('notes.json')); assert isinstance(d.get('docs'),list) and d['docs'],'노트 형식 오류'
                    for name in names:
                        if name=='notes.json': continue
                        if not re.fullmatch(r'(pdf/[a-f0-9]{64}\.pdf|captures/[a-f0-9]{64}\.png|logs/[A-Za-z0-9_-]{1,100}\.jsonl)',name): raise ValueError('지원하지 않는 백업 경로')
                    automatic_backup(force=True)
                    for name in names:
                        if name!='notes.json': atomic(DATA/name,z.read(name))
                    atomic(DATA/'notes.json',z.read('notes.json')); LOG_IDS.clear()
                self.send({'ok':True})
            else: self.send({'error':'not found'},code=404)
        except Exception as e: self.fail(e)

if __name__=='__main__':
    server=ThreadingHTTPServer((args.host,args.port),Handler); url=f'http://{args.host}:{args.port}/'; print(f'EngineeringNote v0.3.6 | {url}\nData: {DATA}\nToken file: {DATA / "token.txt"}\nKeep this window open. Ctrl+C to stop.',flush=True)
    if args.public_origin: print('Public origins: '+', '.join(args.public_origin),flush=True)
    if args.host=='0.0.0.0': print('Warning: use only a trusted private network; never expose HTTP to the Internet.',flush=True)
    if args.open_browser and not args.no_browser: threading.Timer(.6,lambda:webbrowser.open(f'http://127.0.0.1:{args.port}/')).start()
    stop=threading.Event()
    def backup_worker():
        while not stop.is_set():
            try: automatic_backup()
            except Exception as e: print('Automatic backup failed:',e,flush=True)
            stop.wait(300)
    threading.Thread(target=backup_worker,daemon=True).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: stop.set(); server.server_close()
