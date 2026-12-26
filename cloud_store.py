"""Transactional state for the private server. Assets remain in the legacy folders."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import sqlite3
import uuid
import zlib

from cloud_legacy import ident

SETTINGS = frozenset(('recent','aliases','smart','smartRules','enKeys','templates','symbols','glossary','versions'))
# A soft UTF-8 budget; a single large entity is returned atomically.
FEED_PAGE_ROWS = 16
FEED_PAGE_BYTES = 256 * 1024



def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def pack_json(raw):
    """Losslessly compress large JSON strings; old TEXT rows remain readable."""
    if raw is None or isinstance(raw, bytes):
        return raw
    if len(raw)<256:
        return raw
    data=raw.encode('utf-8')
    compressed=zlib.compress(data,3)
    return compressed if len(compressed)+16<len(data) else raw


def unpack_json(raw):
    return zlib.decompress(raw).decode('utf-8') if isinstance(raw,bytes) else raw


def split_state(state):
    if not isinstance(state,dict) or not isinstance(state.get('docs'),list) or not isinstance(state.get('folders',[]),list):
        raise ValueError('노트 형식 오류')
    result={}
    for kind, rows in (('note',state['docs']),('folder',state.get('folders',[]))):
        for row in rows:
            key=(kind,ident(row['id']))
            if key in result:
                raise ValueError('중복 노트 또는 폴더 ID')
            result[key]=row
    result.update({('setting',key):state[key] for key in SETTINGS if key in state})
    return result


class CloudStore:
    def __init__(self,path):
        self.path=path
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
              CREATE TABLE IF NOT EXISTS entities(kind TEXT,id TEXT,revision INTEGER,updated TEXT,value TEXT,PRIMARY KEY(kind,id));
              CREATE TABLE IF NOT EXISTS changes(seq INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT,id TEXT,revision INTEGER,updated TEXT,value TEXT,reason TEXT);
              CREATE INDEX IF NOT EXISTS history ON changes(kind,id,seq);
              CREATE TABLE IF NOT EXISTS requests(client TEXT,id TEXT,payload TEXT,result TEXT,PRIMARY KEY(client,id));
              CREATE TABLE IF NOT EXISTS clients(id TEXT PRIMARY KEY,touched TEXT,pending INTEGER);
              CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,csrf TEXT,expires INTEGER);
              CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY,value TEXT);
            ''')

    @contextmanager
    def connection(self,write=False):
        db=sqlite3.connect(self.path,timeout=20)
        db.row_factory=sqlite3.Row
        db.create_function('en_json_text',1,unpack_json,deterministic=True)
        try:
            if write:
                db.execute('BEGIN IMMEDIATE')
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def unpack(row):
        record=dict(row)
        record['value']=json.loads(unpack_json(record['value'])) if record['value'] is not None else None
        return record

    def get(self,db,kind,key):
        row=db.execute('SELECT * FROM entities WHERE kind=? AND id=?',(kind,key)).fetchone()
        return self.unpack(row) if row else None

    def save(self,db,kind,key,revision,value,reason):
        updated=stamp()
        payload=encode(value) if value is not None else None
        rows=(kind,key,revision,updated,payload)
        db.execute('INSERT INTO entities VALUES(?,?,?,?,?) ON CONFLICT(kind,id) DO UPDATE SET revision=excluded.revision,updated=excluded.updated,value=excluded.value',rows)
        cursor=db.execute('INSERT INTO changes(kind,id,revision,updated,value,reason) VALUES(?,?,?,?,?,?)',(kind,key,revision,updated,pack_json(payload),reason)).lastrowid
        return dict(kind=kind,id=key,revision=revision,updated=updated,value=value,seq=cursor)

    @staticmethod
    def conflict_copy(kind, value):
        key='conflict-'+uuid.uuid4().hex
        if kind=='note':
            value={**value,'id':key,'title':(value.get('title') or '제목 없는 노트')+' (충돌 복사본)'}
        else:
            value={**value,'id':key,'name':(value.get('name') or '폴더')+' (충돌 복사본)'}
        return key,value

    def merge(self,state,db=None):
        items=split_state(state)
        if db is None:
            with self.connection(True) as conn:
                return self.merge(state,conn)
        result=dict(added=0,skipped=0,conflicts=0,notes=len(state['docs']))
        copied_folders={}
        for (kind,key),value in sorted(items.items(),key=lambda item:item[0][0]!='folder'):
            if kind=='note' and value.get('folderId') in copied_folders:
                value={**value,'folderId':copied_folders[value['folderId']]}
            current=self.get(db,kind,key)
            if current is None:
                self.save(db,kind,key,1,value,'migration')
                result['added']+=1
            elif self.equal(kind,current['value'],value):
                result['skipped']+=1
            else:
                copy=self.conflict(db,kind,key,current,value)
                if kind=='folder' and copy:
                    copied_folders[key]=copy['id']
                result['conflicts']+=1
        return result

    def import_initial(self,state):
        with self.connection(True) as db:
            if db.execute("SELECT 1 FROM metadata WHERE key='initial'").fetchone():
                return
            if state:
                self.merge(state,db)
            db.execute("INSERT INTO metadata VALUES('initial',?)",(stamp(),))

    @staticmethod
    def equal(kind,a,b):
        ignored={'note':'updated','folder':'collapsed'}.get(kind)
        if ignored and isinstance(a,dict) and isinstance(b,dict):
            return {k:v for k,v in a.items() if k!=ignored}=={k:v for k,v in b.items() if k!=ignored}
        return a==b

    def conflict(self,db,kind,key,current,value):
        if value is not None and kind in ('note','folder'):
            copy_id,copy=self.conflict_copy(kind,value)
            return self.save(db,kind,copy_id,1,copy,'conflict-copy')
        db.execute('INSERT INTO changes(kind,id,revision,updated,value,reason) VALUES(?,?,?,?,?,?)',(
            kind,key,current['revision'],stamp(),pack_json(encode(value)) if value is not None else None,'conflict-intent'))
        return None

    def sync(self,client,operations,pending):
        ident(client)
        if not isinstance(operations,list) or len(operations)>64:
            raise ValueError('동기화 변경 개수 제한')
        results=[]
        with self.connection(True) as db:
            for op in operations:
                op_id=ident(op['op']);key=ident(op['id']);kind=op['kind'];base=op['base'];value=op.get('value')
                if type(base) is not int or base<0 or kind not in ('note','folder','setting'):
                    raise ValueError('동기화 버전 또는 종류 오류')
                if kind=='setting' and key not in SETTINGS:
                    raise ValueError('지원하지 않는 설정')
                if kind in ('note','folder') and value is not None and (not isinstance(value,dict) or value.get('id')!=key):
                    raise ValueError('ID가 바뀐 변경은 저장할 수 없습니다.')
                raw=encode(op)
                prev=db.execute('SELECT payload,result FROM requests WHERE client=? AND id=?',(client,op_id)).fetchone()
                if prev:
                    if unpack_json(prev['payload'])!=raw:
                        raise ValueError('동일 요청 ID에 서로 다른 데이터')
                    results.append(json.loads(unpack_json(prev['result'])));continue
                current=self.get(db,kind,key)
                revision=current['revision'] if current else 0
                copy=None
                if current and self.equal(kind,current['value'],value):
                    result='unchanged'
                elif revision!=base:
                    result='conflict'
                    copy=self.conflict(db,kind,key,current,value) if current else None
                else:
                    result='saved'
                    current=self.save(db,kind,key,revision+1,value,'edit' if value is not None else 'delete')
                item=dict(op=op_id,status=result,entity=current,copy=copy)
                db.execute('INSERT INTO requests VALUES(?,?,?,?)',(client,op_id,pack_json(raw),pack_json(encode(item))))
                results.append(item)
            db.execute('INSERT INTO clients VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET touched=excluded.touched,pending=excluded.pending',(client,stamp(),int(bool(pending))))
        return results

    def _feed_page(self, rows, *, changes=False):
        """Bound both records and serialized bytes, always advancing a row."""
        entities=[]
        last=None
        # Reserve space for the response envelope, cursor, and separators.
        size=1024
        for index,row in enumerate(rows):
            if index>=FEED_PAGE_ROWS:
                return entities,last,True
            item=None if changes and row['reason']=='conflict-intent' else self.unpack(row)
            if item is not None:
                item_size=len(json.dumps(item,ensure_ascii=False).encode('utf-8'))+2
                if entities and size+item_size>FEED_PAGE_BYTES:
                    return entities,last,True
                entities.append(item)
                size+=item_size
            last=row
        return entities,last,False

    def _snapshot_page(self, db, latest, snapshot):
        first=snapshot is None
        if first:
            anchor=latest
            rows=db.execute('SELECT * FROM entities ORDER BY kind,id LIMIT ?', (FEED_PAGE_ROWS+1,))
        else:
            anchor=snapshot['cursor']
            # An ordered keyset stays stable while rows are edited or added.
            kind,key=snapshot['after']
            rows=db.execute('SELECT * FROM entities WHERE (kind,id)>(?,?) ORDER BY kind,id LIMIT ?',
                            (kind,key,FEED_PAGE_ROWS+1))
        entities,last,more=self._feed_page(rows)
        token=dict(cursor=anchor,after=[last['kind'],last['id']]) if more else None
        # Changes committed after the first page are replayed after the snapshot.
        # A new key inserted behind the keyset or a deletion is therefore included.
        return dict(reset=first,cursor=anchor,entities=entities,snapshot=token,more=more or latest>anchor)

    def feed(self,since,client,pending=False,*,paged=False,snapshot=None):
        ident(client)
        if snapshot is not None:
            if (not paged or not isinstance(snapshot,dict) or
                    type(snapshot.get('cursor')) is not int or snapshot['cursor']<0 or
                    not isinstance(snapshot.get('after'),list) or len(snapshot['after'])!=2 or
                    snapshot['after'][0] not in ('note','folder','setting')):
                raise ValueError('동기화 페이지 위치 오류')
            ident(snapshot['after'][1])
        with self.connection(True) as db:
            latest=db.execute('SELECT COALESCE(MAX(seq),0) FROM changes').fetchone()[0]
            if snapshot is not None and snapshot['cursor']>latest:
                # Database was restored while the client was paging: restart the snapshot.
                snapshot=None
                since=None
            if paged and (snapshot is not None or since is None or since>latest):
                result=self._snapshot_page(db,latest,snapshot)
            elif since is None or since>latest:
                # Compatibility with already-open older clients.
                entities=[self.unpack(r) for r in db.execute('SELECT * FROM entities')]
                result=dict(reset=True,cursor=latest,entities=entities,more=False)
            elif paged:
                rows=db.execute('SELECT * FROM changes WHERE seq>? ORDER BY seq LIMIT ?', (since,FEED_PAGE_ROWS+1))
                entities,last,more=self._feed_page(rows,changes=True)
                result=dict(reset=False,cursor=last['seq'] if last else since,entities=entities,more=more)
            else:
                rows=db.execute('SELECT * FROM changes WHERE seq>? ORDER BY seq LIMIT 65',(since,)).fetchall()
                entities=[self.unpack(r) for r in rows[:64] if r['reason']!='conflict-intent']
                result=dict(reset=False,cursor=rows[min(64,len(rows))-1]['seq'] if rows else since,entities=entities,more=len(rows)>64)
            db.execute('INSERT INTO clients VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET touched=excluded.touched,pending=excluded.pending',(client,stamp(),int(bool(pending))))
            return result

    def state(self):
        state={'docs':[],'folders':[]}
        with self.connection() as db:
            for row in db.execute('SELECT * FROM entities WHERE value IS NOT NULL ORDER BY updated DESC,id'):
                item=self.unpack(row);kind=item['kind'];value=item['value']
                if kind=='note':
                    value['updated']=int(datetime.fromisoformat(item['updated']).timestamp()*1000)
                    state['docs'].append(value)
                elif kind=='folder':
                    state['folders'].append(value)
                else:
                    state[item['id']]=value
        if state['docs']:
            state['active']=state['docs'][0]['id']
        return state

    def history(self,kind,key):
        with self.connection() as db:
            return [dict(r) for r in db.execute('SELECT seq,revision,updated,reason FROM changes WHERE kind=? AND id=? ORDER BY seq DESC LIMIT 100',(kind,key))]

    def compare_conflict(self,key):
        with self.connection() as db:
            copy=self.get(db,'note',key)
            if not key.startswith('conflict-') or not copy or copy['value'] is None:
                raise ValueError('비교할 수 있는 복사본이 없습니다.')
            row=db.execute("SELECT json_extract(en_json_text(result),'$.entity.id') FROM requests WHERE json_extract(en_json_text(result),'$.copy.id')=? LIMIT 1",(key,)).fetchone()
            original=self.get(db,'note',row[0]) if row and row[0] else None
            inferred=False
            if not row:
                title=copy['value'].get('title','').removesuffix(' (충돌 복사본)')
                matches=db.execute("SELECT * FROM entities WHERE kind='note' AND id NOT LIKE 'conflict-%' AND json_extract(value,'$.title')=? LIMIT 2",(title,)).fetchall()
                if len(matches)==1:
                    original=self.unpack(matches[0]);inferred=True
            def contents(item):
                value=item['value'] if item else None
                return {k:v for k,v in value.items() if k not in ('id','updated','title')} if value is not None else None
            return {'copy':copy,'original':original,'inferred':inferred,'duplicate':contents(original)==contents(copy)}

    def recover(self,kind,key,seq):
        with self.connection(True) as db:
            row=db.execute('SELECT * FROM changes WHERE seq=? AND kind=? AND id=?',(seq,kind,key)).fetchone()
            if not row or row['value'] is None or kind not in ('note','folder'):
                raise ValueError('복구할 수 있는 버전이 아닙니다.')
            value=self.unpack(row)['value']
            copy_id,copy=self.conflict_copy(kind,value)
            return self.save(db,kind,copy_id,1,copy,'recovery-copy')
