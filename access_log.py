"""Compact, privacy-preserving terminal access logs for both server modes."""
import re
import threading
import time

_LOCK=threading.Lock()
# Only known route names are printed. Never log query strings, request lines,
# headers, filenames, arbitrary paths, or request bodies.
_ROUTES=frozenset((
    '/', '/login', '/logout', '/auth/login', '/auth/logout', '/state',
    '/sync', '/sync/session', '/sync/admin', '/sync/history', '/sync/conflict',
    '/sync/recover', '/sync/backup', '/sync/import', '/sync/update-check',
    '/health', '/upload', '/paste-image', '/capture', '/original', '/render',
    '/page', '/search', '/export-pdf', '/export-lecture', '/backup', '/restore',
    '/logs', '/log', '/app-extra.js', '/app-state.js', '/cloud.js',
    '/cloud-core.js', '/cloud-shell', '/cloud-sw.js', '/cloud-login.js',
))
_QUIET_GET=frozenset(('/sync','/health','/render','/page','/capture','/cloud.js',
    '/cloud-core.js','/cloud-shell','/cloud-sw.js','/cloud-login.js','/app-extra.js','/app-state.js'))
_LABELS={
    ('POST','/auth/login'):'로그인', ('POST','/login'):'로그인',
    ('POST','/auth/logout'):'로그아웃', ('POST','/logout'):'로그아웃',
    ('GET','/sync/session'):'접속 인증', ('GET','/state'):'노트 불러오기',
    ('POST','/sync'):'동기화 저장', ('POST','/state'):'노트 저장',
    ('POST','/upload'):'PDF 업로드', ('GET','/original'):'PDF 다운로드',
    ('POST','/paste-image'):'이미지 저장', ('POST','/export-pdf'):'주석 PDF 내보내기',
    ('POST','/export-lecture'):'강의 ZIP 내보내기', ('GET','/backup'):'전체 백업 다운로드',
    ('POST','/sync/backup'):'수동 백업 요청', ('POST','/restore'):'백업 복원',
    ('POST','/sync/import'):'데이터 병합', ('POST','/log'):'강의 기록 저장',
}
def event(message):
    with _LOCK:
        try:
            print(f'[{time.strftime("%Y-%m-%d %H:%M:%S")}] {message}',flush=True)
        except OSError:
            # A full/unavailable log filesystem must not abort HTTP responses
            # or kill a maintenance worker. The original error is tracked by
            # the caller independently of terminal output.
            pass

class AccessLogMixin:
    def log_message(self,*args):
        # BaseHTTPRequestHandler also logs raw malformed request lines here.
        # log_request below is the sole source of request logs.
        pass

    def log_request(self,code='-',size='-'):
        try: status=int(code)
        except (ValueError,TypeError): return
        method=getattr(self,'command',None)
        if method not in ('GET','POST','HEAD','OPTIONS','PUT','DELETE','PATCH'):
            method='REQUEST'
        route=getattr(self,'path','').split('?',1)[0]
        if route not in _ROUTES: route='[other]'
        # Hide normal polling, page images and assets, but retain failures.
        if status<400 and method=='GET' and (route in _QUIET_GET or route=='[other]'): return
        # Repeated background failures (for example an expired login) are summarized
        # by allowing at most one matching error per minute per server.
        if status>=400 and method=='GET' and route in _QUIET_GET:
            key=(method,route,status)
            now=time.monotonic()
            with _LOCK:
                seen=getattr(self.server,'_access_errors',None)
                if seen is None: seen=self.server._access_errors={}
                if now-seen.get(key,float('-inf'))<60: return
                seen[key]=now
        label=_LABELS.get((method,route),'')
        if status>=400: label=(label+' 실패').strip() if label else '요청 오류'
        elif (method,route) in (('POST','/auth/login'),('POST','/login')) and status in (200,303): label='로그인 성공'
        elif (method,route)==('GET','/sync/session') and status==200: label='접속 인증 성공'
        elif route=='/' and method=='GET': label='페이지 접속' if status==200 else '로그인 화면 이동'
        elif status>=300 and status<400: label='이동'
        # Address is the actual TCP peer, which may be loopback behind Serve.
        peer=str(self.client_address[0])
        if not re.fullmatch(r'[0-9a-fA-F:.]+',peer): peer='-'
        event(f'{peer} | {method} {route} {status}'+(f' | {label}' if label else ''))
