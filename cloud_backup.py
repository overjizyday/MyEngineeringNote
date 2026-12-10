from datetime import date, timedelta
from hashlib import sha256
import json
import errno
from pathlib import Path
import re
import shutil
import tempfile
import time
import sqlite3
from zipfile import ZipFile, ZIP_DEFLATED, ZIP_STORED

import cloud_legacy as server
from cloud_store import encode, split_state

ASSET=re.compile(r'pdf/[a-f0-9]{64}\.pdf|captures/[a-f0-9]{64}\.png|logs/[A-Za-z0-9_-]{1,100}\.jsonl')


# Leave space for live writes, WAL and filesystem metadata. Each output is
# staged and checked separately because backup destinations may be different disks.
BACKUP_RESERVE=512*1024**2


def require_space(folder,needed):
    folder=Path(folder)
    while not folder.exists():
        folder=folder.parent
    if shutil.disk_usage(folder).free < needed+BACKUP_RESERVE:
        raise OSError(errno.ENOSPC,'백업 공간 부족 (512 MiB 여유 공간 유지)')


def file_hash(path):
    digest=sha256()
    with path.open('rb') as source:
        for block in iter(lambda:source.read(1024*1024),b''):
            digest.update(block)
    return digest.hexdigest()


def write_archive(target,root,state):
    with ZipFile(target,'w',ZIP_DEFLATED,compresslevel=3) as archive:
        archive.writestr('notes.json',encode(state))
        for name,ext in (('pdf','pdf'),('captures','png'),('logs','jsonl')):
            for path in sorted((root/name).glob('*.'+ext)):
                relative=path.relative_to(root).as_posix()
                if path.is_file() and not path.is_symlink() and ASSET.fullmatch(relative):
                    archive.write(path,relative,compress_type=ZIP_DEFLATED if name=='logs' else ZIP_STORED)


def backup(target,store,root):
    with server.LOCK:
        state=store.state()
        # ZIP_STORED assets dominate size; use uncompressed JSON/log sizes
        # plus conservative ZIP header overhead rather than guessing ratios.
        needed=len(encode(state).encode('utf-8'))+1024**2
        for name,ext in (('pdf','pdf'),('captures','png'),('logs','jsonl')):
            for asset in (root/name).glob('*.'+ext):
                if asset.is_file() and not asset.is_symlink() and ASSET.fullmatch(asset.relative_to(root).as_posix()):
                    needed+=asset.stat().st_size+1024
        require_space(Path(target).parent,needed)
        write_archive(target,root,state)


def history_snapshot(target,store):
    with store.connection() as source:
        size=source.execute('PRAGMA page_size').fetchone()[0]*source.execute('PRAGMA page_count').fetchone()[0]
    require_space(target.parent,size+16*1024**2)
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as temporary:
        path=Path(temporary.name)
    try:
        with store.connection() as source:
            db=sqlite3.connect(path)
            try:
                source.backup(db)
                db.execute('DELETE FROM sessions')
                db.execute('DELETE FROM clients')
                db.commit()
                if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':
                    raise ValueError('이력 스냅샷 무결성 오류')
            finally:
                db.close()
        path.replace(target)
    finally:
        path.unlink(missing_ok=True)
        # These sidecars belong only to the unique staging database.
        for suffix in ('-journal','-wal','-shm'):
            Path(str(path)+suffix).unlink(missing_ok=True)


def copy_file(source,target):
    require_space(target.parent,source.stat().st_size)
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as stream:
        path=Path(stream.name)
        try:
            with source.open('rb') as data:
                shutil.copyfileobj(data,stream,1024**2)
            stream.close()
            path.replace(target)
        finally:
            stream.close();path.unlink(missing_ok=True)


def verified_backup(destination,write):
    destination.parent.mkdir(parents=True,exist_ok=True)
    require_space(destination.parent,0)
    with tempfile.NamedTemporaryFile(dir=destination.parent,delete=False) as target:
        tmp=Path(target.name)
    try:
        write(tmp)
        with ZipFile(tmp) as archive:
            if archive.testzip() is not None:
                raise ValueError('백업 파일 무결성 오류')
        tmp.replace(destination)
    finally:
        tmp.unlink(missing_ok=True)


def merge_logs(target,source):
    known=set()
    with tempfile.NamedTemporaryFile(dir=target.parent,delete=False) as temp:
        path=Path(temp.name)
        try:
            for item in (target,source):
                with item.open('rb') as stream:
                    for raw in stream:
                        if not raw.strip():
                            continue
                        row=json.loads(raw)
                        key=row.get('id') or sha256(raw).hexdigest()
                        # Preserve a genuinely different event even if an old client reused its ID.
                        key=(key,sha256(encode(row).encode()).digest())
                        if key not in known:
                            known.add(key)
                            temp.write(encode(row).encode()+b'\n')
        except Exception:
            temp.close();path.unlink(missing_ok=True)
            raise
    path.replace(target)


def import_archive(source,store,root,max_bytes):
    with ZipFile(source) as archive, tempfile.TemporaryDirectory(dir=root) as staging:
        files=archive.infolist();names=[f.filename for f in files]
        if len(set(names))!=len(names) or 'notes.json' not in names or sum(f.file_size for f in files)>max_bytes*3:
            raise ValueError('백업 구조 또는 압축 해제 용량 오류')
        if any(name!='notes.json' and not ASSET.fullmatch(name) for name in names):
            raise ValueError('지원하지 않는 백업 경로')
        if archive.getinfo('notes.json').file_size>100*1024**2:
            raise ValueError('노트 백업 크기 제한 초과')
        state=json.loads(archive.read('notes.json'))
        split_state(state)
        assets={}
        for i,name in enumerate(names):
            if name=='notes.json':
                continue
            staged=Path(staging)/str(i)
            with archive.open(name) as stream, staged.open('wb') as target:
                shutil.copyfileobj(stream,target,1024**2)
            digest=file_hash(staged)
            if not name.startswith('logs/') and digest!=Path(name).stem:
                raise ValueError('PDF 또는 이미지 해시 불일치')
            if name.startswith('logs/'):
                with staged.open('rb') as stream:
                    for raw in stream:
                        if raw.strip() and not isinstance(json.loads(raw),dict):
                            raise ValueError('활동 기록 형식 오류')
            assets[name]=(staged,digest)
        with server.LOCK,store.connection(True) as db:
            for name,(staged,digest) in assets.items():
                dest=root/name
                if not dest.exists():
                    staged.replace(dest)
                elif file_hash(dest)!=digest:
                    if not name.startswith('logs/'):
                        raise ValueError('기존 자산 해시 불일치')
                    merge_logs(dest,staged)
            key='import:'+sha256(encode(state).encode()).hexdigest()
            previous=db.execute('SELECT value FROM metadata WHERE key=?',(key,)).fetchone()
            result=json.loads(previous[0]) if previous else store.merge(state,db)
            if not previous:
                db.execute('INSERT INTO metadata VALUES(?,?)',(key,encode(result)))
        return {**result,'assets':{k:v[1] for k,v in assets.items()},'pdfs':sum(k.startswith('pdf/') for k in assets),'duplicate':bool(previous)}


def maintain_backups(store,root,config):
    folder=Path(config['backup_dir']).expanduser()
    today=date.today()
    latest=folder/('daily-'+today.isoformat()+'.zip')
    interval=float(config.get('backup_interval_hours',24))*3600
    if interval<3600:
        raise ValueError('백업 간격의 최솟값은 1시간입니다.')
    history=latest.with_suffix('.sqlite3')
    if not latest.exists() or time.time()-latest.stat().st_mtime>=interval:
        with server.LOCK:
            verified_backup(latest,lambda path:backup(path,store,root))
    # A failed history snapshot must not repeatedly rewrite a good ZIP.
    if not history.exists() or history.stat().st_mtime_ns<latest.stat().st_mtime_ns:
        with server.LOCK:
            history_snapshot(history,store)
    periods={
        'daily': (today,config.get('daily_keep',7),lambda i:today-timedelta(days=i)),
        'weekly': (today-timedelta(days=today.weekday()),config.get('weekly_keep',4),lambda i:today-timedelta(days=today.weekday()+7*i)),
        'monthly': (today.replace(day=1),config.get('monthly_keep',6),lambda i:date((today.year*12+today.month-1-i)//12,(today.month-1-i)%12+1,1))}
    external=config.get('external_backup_dir')
    if external and not Path(external).expanduser().is_dir():
        raise OSError('외부 백업 디렉터리를 사용할 수 없습니다.')
    for prefix,(period,keep,subtract) in periods.items():
        if not 0<=int(keep)<=365:
            raise ValueError('백업 보존 개수 오류')
        expected={prefix+'-'+subtract(i).isoformat()+'.zip' for i in range(int(keep))}
        current=folder/(prefix+'-'+period.isoformat()+'.zip')
        if current.name in expected and not current.exists():
            require_space(current.parent,latest.stat().st_size)
            verified_backup(current,lambda path:shutil.copyfile(latest,path))
        current_db=current.with_suffix('.sqlite3')
        if current.exists() and not current_db.exists():
            copy_file(history,current_db)
        if external and current.exists():
            copy=Path(external).expanduser()/current.name
            if not copy.exists() or file_hash(copy)!=file_hash(current):
                require_space(copy.parent,current.stat().st_size)
                verified_backup(copy,lambda path:shutil.copyfile(current,path))
            copy_db=copy.with_suffix('.sqlite3')
            if not copy_db.exists() or file_hash(copy_db)!=file_hash(current_db):
                copy_file(current_db,copy_db)
        for location in {folder,*([Path(external).expanduser()] if external else [])}:
            for old in location.glob(prefix+'-*.zip'):
                if old!=latest and re.fullmatch(prefix+r'-\d{4}-\d{2}-\d{2}\.zip',old.name) and old.name not in expected:
                    old.unlink()
                    old.with_suffix('.sqlite3').unlink(missing_ok=True)
    return latest
