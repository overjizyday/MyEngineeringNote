"""Internal helpers used by the phone release script."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlsplit
from urllib.request import Request

import cloud_legacy as server
from cloud_server import read_config
from cloud_store import stamp
from cloud_backup import copy_file
from cloud_transport import direct_opener


def restore_database(root,snapshot):
    snapshot=Path(snapshot)
    if not snapshot.is_file():
        raise FileNotFoundError(snapshot)
    with closing(sqlite3.connect(snapshot)) as candidate:
        if candidate.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
            raise ValueError('SQLite 롤백 스냅샷 무결성 검사 실패')
    for name in ('cloud.sqlite3-wal','cloud.sqlite3-shm'):
        (root/name).unlink(missing_ok=True)
    copy_file(snapshot,root/'cloud.sqlite3')


def check_health(config):
    origin=config['origin']
    opener=direct_opener(origin,ca=config.get('tls_ca'))
    if config.get('tailscale_proxy') is True:
        # Userspace Tailscale need not route the container's own tailnet IP.
        # Check the local backend with the original Host, without relaxing its guards.
        request=Request(f"http://127.0.0.1:{config['port']}/login",
                        headers={'Host':urlsplit(origin).netloc})
    else:
        request=origin+'/login'
    for _ in range(24):
        try:
            with opener.open(request,timeout=2) as response:
                if response.status==200 and b'EngineeringNote' in response.read(8192):
                    return
        except OSError:
            time.sleep(1)
    raise SystemExit('개인 서버 응답 확인 실패')


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('config')
    parser.add_argument('action',choices=('ref','mode','data','idle','snapshot','restore-db','verify','health','status'))
    parser.add_argument('value',nargs='?')
    parser.add_argument('detail',nargs='?')
    args=parser.parse_args()
    config=read_config(args.config)
    root=Path(config['data_dir']);db=root/'cloud.sqlite3'
    if args.action=='ref':
        print(config.get('update_ref','main'))
    elif args.action=='mode':
        print(config.get('update_mode','manual'))
    elif args.action=='data':
        print(root)
    elif args.action=='idle':
        if db.exists():
            with sqlite3.connect(db) as conn:
                if conn.execute("SELECT 1 FROM clients WHERE julianday('now')-julianday(touched)<120.0/86400 LIMIT 1").fetchone():
                    raise SystemExit('최근 2분 이내 연결된 편집기가 있습니다. 브라우저를 닫고 다시 실행하세요.')
    elif args.action=='snapshot':
        if db.exists():
            with sqlite3.connect(db) as source,sqlite3.connect(args.value) as target:
                source.backup(target)
    elif args.action=='restore-db':
        restore_database(root,args.value)
    elif args.action=='verify':
        if not db.exists():
            return
        with sqlite3.connect(db) as conn:
            if conn.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                raise SystemExit('SQLite 무결성 검사 실패')
    elif args.action=='health':
        check_health(config)
    else:
        root.mkdir(parents=True,exist_ok=True)
        server.atomic(root/'update-status.json',json.dumps({'at':stamp(),'state':args.value,'release':args.detail},ensure_ascii=False).encode())


if __name__=='__main__':
    main()
