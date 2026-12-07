from __future__ import annotations
import argparse, hashlib, io, json, os, re, secrets, sys, tempfile, threading, webbrowser, zipfile
from pathlib import Path
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs
import pymupdf as fitz

ROOT=Path(__file__).resolve().parent
parser=argparse.ArgumentParser(); parser.add_argument('--port',type=int,default=8764); parser.add_argument('--data',type=Path,default=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'EngineeringNote-v0.1'); parser.add_argument('--no-browser',action='store_true'); args=parser.parse_args()
DATA=args.data.resolve(); DATA.mkdir(parents=True,exist_ok=True)
for folder in ('pdf','captures','logs'): (DATA/folder).mkdir(exist_ok=True)
TOKEN=secrets.token_hex(24); LOCK=threading.RLock(); PDF_LOCK=threading.RLock(); HEX=re.compile(r'^[a-f0-9]{64}$'); ID=re.compile(r'^[A-Za-z0-9_-]{1,100}$')
MAX_UPLOAD=350*1024*1024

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
    def log_message(self,*a): pass
    def send(self,raw,kind='application/json',code=200):
        if isinstance(raw,(dict,list)) or raw is None: raw=json.dumps(raw,ensure_ascii=False).encode('utf-8')
        self.send_response(code); self.send_header('Content-Type',kind); self.send_header('Content-Length',str(len(raw))); self.send_header('Cache-Control','no-store'); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Referrer-Policy','no-referrer'); self.end_headers(); self.wfile.write(raw)
    def guard(self,write=False):
        if self.headers.get('Host') not in (f'127.0.0.1:{args.port}',f'localhost:{args.port}'): raise ValueError('로컬 주소만 허용됩니다.')
        if write and self.headers.get('X-Local-Token')!=TOKEN: raise ValueError('잘못된 요청 토큰')
    def body(self):
        n=int(self.headers.get('Content-Length','0')); assert 0<=n<=MAX_UPLOAD,'파일 크기 제한 초과'; return self.rfile.read(n)
    def obj(self): return json.loads(self.body())
    def fail(self,e):
        try: self.send({'error':str(e) or type(e).__name__},code=400)
        except (BrokenPipeError,ConnectionResetError): pass
    def do_GET(self):
        try:
            self.guard(); u=urlparse(self.path); path=u.path; q=parse_qs(u.query); get=lambda k,default=None:q.get(k,[default])[0]
            if path=='/':
                html=(ROOT/'app.html').read_text(encoding='utf-8').replace('__LOCAL_TOKEN__',TOKEN); self.send(html.encode(),'text/html; charset=utf-8')
            elif path=='/app-extra.js': self.send((ROOT/'app-extra.js').read_bytes(),'text/javascript; charset=utf-8')
            elif path=='/state':
                with LOCK: self.send({'state':state()})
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
                with LOCK:
                    with tempfile.TemporaryFile() as f:
                        with zipfile.ZipFile(f,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
                            for p in [DATA/'notes.json',*DATA.glob('pdf/*.pdf'),*DATA.glob('captures/*.png'),*DATA.glob('logs/*.jsonl')]:
                                if p.is_file():
                                    method=zipfile.ZIP_STORED if p.suffix in ('.pdf','.png') else zipfile.ZIP_DEFLATED
                                    z.write(p,p.relative_to(DATA).as_posix(),compress_type=method,compresslevel=3)
                        size=f.tell(); f.seek(0); self.send_response(200); self.send_header('Content-Type','application/zip'); self.send_header('Content-Disposition','attachment; filename="EngineeringNote-backup.zip"'); self.send_header('Content-Length',str(size)); self.end_headers()
                        while chunk:=f.read(1024*1024): self.wfile.write(chunk)
            else: self.send({'error':'not found'},code=404)
        except Exception as e: self.fail(e)
    def do_POST(self):
        try:
            self.guard(True); path=urlparse(self.path).path
            if path=='/state':
                raw=self.body(); d=json.loads(raw); assert isinstance(d.get('docs'),list),'노트 형식 오류'
                with LOCK: atomic(DATA/'notes.json',raw)
                self.send({'ok':True})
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
                with LOCK, (DATA/'logs'/(sid+'.jsonl')).open('a',encoding='utf-8',newline='\n') as f:
                    for row in rows: f.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
                    f.flush(); os.fsync(f.fileno())
                self.send({'ok':True})
            elif path=='/export-pdf':
                a=self.obj()
                with PDF_LOCK: raw=annotated_pdf(pdfpath(a['id']),a['annotations'])
                self.send(raw,'application/pdf')
            elif path=='/export-lecture':
                a=self.obj(); note_id=ident(a['note_id']); exports=a['exports']
                with tempfile.TemporaryFile() as f:
                    with LOCK:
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
                    names=z.namelist(); assert 'notes.json' in names,'notes.json이 없는 백업입니다.'; assert sum(i.file_size for i in z.infolist())<=MAX_UPLOAD*3,'압축 해제 용량 제한 초과'
                    d=json.loads(z.read('notes.json')); assert isinstance(d.get('docs'),list) and d['docs'],'노트 형식 오류'
                    for name in names:
                        if name=='notes.json': continue
                        if not re.fullmatch(r'(pdf/[a-f0-9]{64}\.pdf|captures/[a-f0-9]{64}\.png|logs/[A-Za-z0-9_-]{1,100}\.jsonl)',name): raise ValueError('지원하지 않는 백업 경로')
                    for name in names:
                        if name!='notes.json': atomic(DATA/name,z.read(name))
                    atomic(DATA/'notes.json',z.read('notes.json'))
                self.send({'ok':True})
            else: self.send({'error':'not found'},code=404)
        except Exception as e: self.fail(e)

if __name__=='__main__':
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler); url=f'http://127.0.0.1:{args.port}/'; print(f'EngineeringNote v0.3.6 | {url}\nData: {DATA}\nKeep this window open. Ctrl+C to stop.',flush=True)
    if not args.no_browser: threading.Timer(.6,lambda:webbrowser.open(url)).start()
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
