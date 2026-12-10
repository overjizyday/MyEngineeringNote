import errno
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from access_log import event
from cloud_backup import history_snapshot, require_space
from cloud_store import CloudStore, encode, pack_json, unpack_json
from compact_cloud_db import compact_copy


class StorageTests(unittest.TestCase):
    def test_compressed_sync_and_legacy_rows(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'cloud.sqlite3'
            store=CloudStore(path)
            note={'id':'a','title':'노트','html':'반복 내용'*20000}
            # Simulate rows from a pre-compression database.
            with store.connection(True) as db:
                db.execute('INSERT INTO entities VALUES(?,?,?,?,?)',('note','a',1,'2026-01-01T00:00:00+00:00',encode(note)))
                db.execute('INSERT INTO changes(kind,id,revision,updated,value,reason) VALUES(?,?,?,?,?,?)',
                           ('note','a',1,'2026-01-01T00:00:00+00:00',encode(note),'edit'))
            changed={**note,'html':note['html']+'new'}
            op={'op':'edit','id':'a','kind':'note','base':1,'value':changed}
            first=store.sync('client',[op],False)
            self.assertEqual(first,store.sync('client',[op],False))
            with self.assertRaises(ValueError):
                store.sync('client',[{**op,'value':note}],False)
            self.assertEqual(store.feed(0,'client')['entities'][0]['value'],note)
            self.assertEqual(store.feed(0,'client')['entities'][1]['value'],changed)
            conflict=store.sync('client',[{**op,'op':'stale','value':{**note,'html':note['html']+'conflict'}}],False)[0]
            self.assertEqual(store.compare_conflict(conflict['copy']['id'])['original']['id'],'a')
            with store.connection() as db:
                self.assertEqual(db.execute('SELECT typeof(value) FROM changes WHERE seq=2').fetchone()[0],'blob')
                self.assertEqual(db.execute("SELECT typeof(payload) FROM requests WHERE id='edit'").fetchone()[0],'blob')
            target=Path(root)/'compact.sqlite3'
            compact_copy(path,target)
            reopened=CloudStore(target)
            self.assertEqual(reopened.state(),store.state())
            self.assertEqual(reopened.feed(0,'client'),store.feed(0,'client'))
            self.assertEqual(reopened.sync('client',[op],False),first)
            self.assertEqual(reopened.compare_conflict(conflict['copy']['id']),store.compare_conflict(conflict['copy']['id']))
            with reopened.connection() as db:
                self.assertEqual(db.execute('SELECT typeof(value) FROM changes WHERE seq=1').fetchone()[0],'blob')
            with store.connection() as db:
                self.assertEqual(db.execute('SELECT typeof(value) FROM changes WHERE seq=1').fetchone()[0],'text')
            with self.assertRaises(FileExistsError):
                compact_copy(path,target)

    def test_storage_guard_and_log_failure(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)
            store=CloudStore(path/'cloud.sqlite3')
            with patch('cloud_backup.shutil.disk_usage',return_value=shutil._ntuple_diskusage(1024,1023,1)):
                with self.assertRaises(OSError) as raised:
                    require_space(path,1)
                self.assertEqual(raised.exception.errno,errno.ENOSPC)
                with self.assertRaises(OSError):
                    history_snapshot(path/'daily.sqlite3',store)
            self.assertFalse((path/'daily.sqlite3').exists())
            with patch('builtins.print',side_effect=OSError(errno.ENOSPC,'full')):
                event('test')

    def test_pack_roundtrip(self):
        for raw in (None,'{}','한글'*10000):
            self.assertEqual(unpack_json(pack_json(raw)),raw)


if __name__=='__main__':
    unittest.main()
