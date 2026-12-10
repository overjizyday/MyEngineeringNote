"""Build a smaller, lossless copy of cloud.sqlite3. Never replace the source."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile

from cloud_store import pack_json, unpack_json

TABLES={'entities','changes','requests','clients','sessions','metadata'}
RESERVE=512*1024**2


def quote(name):
    return '"'+name.replace('"','""')+'"'


def compact_copy(source, destination):
    source=Path(source).expanduser().resolve(strict=True)
    destination=Path(destination).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not destination.parent.is_dir():
        raise FileNotFoundError(destination.parent)
    if shutil.disk_usage(destination.parent).free<RESERVE:
        raise OSError('512 MiB 이상의 여유 공간이 필요합니다.')
    fd,name=tempfile.mkstemp(prefix='.en-compact-',suffix='.sqlite3',dir=destination.parent)
    os.close(fd)
    staging=Path(name)
    try:
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro',uri=True)) as old, closing(sqlite3.connect(staging)) as new:
            old.execute('PRAGMA query_only=ON')
            old.execute('BEGIN')
            # A bounded cache and no large on-disk sort during the copy.
            new.execute('PRAGMA cache_size=-16384')
            new.execute('PRAGMA temp_store=MEMORY')
            new.execute('PRAGMA journal_mode=DELETE')
            schema=old.execute("SELECT type,name,sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type,name").fetchall()
            tables={name for kind,name,sql in schema if kind=='table'}
            if tables!=TABLES or any(kind not in ('table','index') for kind,_,_ in schema):
                raise ValueError('지원하지 않는 DB 스키마입니다. 원본은 수정하지 않았습니다.')
            new.execute('PRAGMA application_id='+str(old.execute('PRAGMA application_id').fetchone()[0]))
            new.execute('PRAGMA user_version='+str(old.execute('PRAGMA user_version').fetchone()[0]))
            for kind,name,sql in schema:
                if kind=='table':
                    new.execute(sql)
            new.commit()
            for table in sorted(tables):
                q=quote(table)
                rows=old.execute('SELECT * FROM '+q)
                cols=[col[0] for col in rows.description]
                fields={'changes':('value',),'requests':('payload','result')}.get(table,())
                indexes=[cols.index(field) for field in fields]
                insert='INSERT INTO '+q+' VALUES('+','.join('?' for _ in cols)+')'
                count=0
                # Small transactions avoid staging another large rollback journal.
                while True:
                    batch=rows.fetchmany(16)
                    if not batch:
                        break
                    if shutil.disk_usage(destination.parent).free<RESERVE:
                        raise OSError('복사 중 여유 공간 부족: 원본은 보존됩니다.')
                    packed=[]
                    for row in batch:
                        row=list(row)
                        for i in indexes:
                            raw=unpack_json(row[i])
                            row[i]=pack_json(raw)
                            if unpack_json(row[i])!=raw:
                                raise ValueError('압축 검증 실패')
                        packed.append(row)
                    with new:
                        new.executemany(insert,packed)
                    count+=len(packed)
                if count!=new.execute('SELECT COUNT(*) FROM '+q).fetchone()[0]:
                    raise ValueError('행 개수 불일치: '+table)
                print(table,count,flush=True)
            # AUTOINCREMENT must retain the original high-water mark.
            sequence=old.execute('SELECT name,seq FROM sqlite_sequence').fetchall()
            with new:
                new.execute('DELETE FROM sqlite_sequence')
                new.executemany('INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)',sequence)
                for kind,name,sql in schema:
                    if kind=='index':
                        new.execute(sql)
            if new.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
                raise ValueError('복사본 무결성 검증 실패')
        # Publish without overwriting any existing file, even if created meanwhile.
        os.link(staging,destination)
        return destination
    finally:
        staging.unlink(missing_ok=True)
        for suffix in ('-journal','-wal','-shm'):
            Path(str(staging)+suffix).unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('destination',type=Path)
    args=parser.parse_args()
    result=compact_copy(args.source,args.destination)
    print('검증된 복사본:',result)
    print('원본은 그대로 유지되었습니다. 서버를 자동으로 교체하지 않습니다.')


if __name__=='__main__':
    main()
