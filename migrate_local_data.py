"""Back up and merge a legacy Windows data directory into a private server."""
import argparse
import getpass
import hashlib
import http.cookiejar
import json
import os
from datetime import datetime
from pathlib import Path
import ssl
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPCookieProcessor, HTTPSHandler
import webbrowser
from zipfile import ZipFile


def server_url(value):
    value=value.strip().rstrip('/')
    url=urlsplit(value)
    local=url.hostname in ('localhost','127.0.0.1','::1')
    if not url.hostname or url.username or url.password or url.path or url.query or url.fragment or (
        url.scheme!='https' and not(local and url.scheme=='http')
    ):
        raise ValueError('HTTPS 개인 서버 주소를 입력하세요.')
    return value


def migrate(args):
    from cloud_backup import verified_backup,write_archive
    url=server_url(args.server or input('개인 서버 HTTPS 주소: '))
    root=args.data.expanduser().resolve()
    with (root/'notes.json').open(encoding='utf-8') as stream:
        state=json.load(stream)
    destination=args.backup or root.parent/('EngineeringNote-before-migration-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.zip')
    if destination.exists():
        raise FileExistsError('기존 백업은 덮어쓰지 않습니다.')
    verified_backup(destination,lambda path:write_archive(path,root,state))
    hashes={}
    with ZipFile(destination) as z:
        for entry in z.infolist():
            if entry.filename=='notes.json':
                continue
            digest=hashlib.sha256()
            with z.open(entry) as src:
                for block in iter(lambda:src.read(1024**2),b''):
                    digest.update(block)
            hashes[entry.filename]=digest.hexdigest()
    context=ssl.create_default_context(cafile=str(args.ca) if args.ca else None)
    opener=build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()),HTTPSHandler(context=context))
    password=getpass.getpass('서버 비밀번호: ')
    origin={'Origin':url}
    with opener.open(Request(url+'/auth/login',urlencode({'password':password}).encode(),origin),timeout=15):
        pass
    with opener.open(url+'/sync/session',timeout=15) as response:
        csrf=json.load(response)['csrf']
    with destination.open('rb') as stream:
        headers={**origin,'X-Local-Token':csrf,'Content-Length':str(destination.stat().st_size),'Content-Type':'application/zip'}
        with opener.open(Request(url+'/sync/import',stream,headers,method='POST'),timeout=900) as response:
            result=json.load(response)
    if result['notes']!=len(state['docs']) or result['assets']!=hashes or result['pdfs']!=sum(k.startswith('pdf/') for k in hashes):
        raise RuntimeError('서버 수신 파일 해시 또는 개수가 일치하지 않습니다. 이전 전 백업은 보관됩니다.')
    print(f"이전 검증 완료 · 노트 {result['notes']}개 · PDF {result['pdfs']}개 · 충돌 {result['conflicts']}건")
    print('이전 전 백업:',destination)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--server')
    parser.add_argument('--data',type=Path,default=Path(os.getenv('LOCALAPPDATA',str(Path.home())))/'EngineeringNote-v0.1')
    parser.add_argument('--backup',type=Path)
    parser.add_argument('--ca',type=Path)
    parser.add_argument('--open',action='store_true',help='브라우저에서 개인 서버 열기')
    args=parser.parse_args()
    if args.open:
        webbrowser.open(server_url(args.server or os.getenv('EN_CLOUD_ORIGIN') or input('개인 서버 HTTPS 주소: ')))
    else:
        migrate(args)


if __name__=='__main__':
    main()
