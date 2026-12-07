import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen

from cloud_launch import prepare_config, foreground_lock, ensure_serve


class LaunchTest(unittest.TestCase):
    def test_existing_chromebook_config_keeps_data_and_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'config.json'
            data=Path(tmp)/'existing-data'
            original={'bind':'127.0.0.1','origin':'http://100.99.1.2:8763','port':8763,'tailscale_proxy':True,
                      'data_dir':str(data),'backup_dir':str(data/'backups'),'external_backup_dir':'/external','weekly_keep':4,'update_ref':'dev/v0.4.0'}
            path.write_text(json.dumps(original))
            with patch('cloud_launch.tailnet_ip',return_value='100.99.1.3'):
                cfg=prepare_config(path)
            self.assertEqual(cfg['data_dir'],str(data))
            self.assertEqual(cfg['backup_dir'],str(data/'backups'))
            self.assertEqual(cfg['external_backup_dir'],'/external')
            self.assertEqual(cfg['weekly_keep'],4)
            self.assertEqual(cfg['update_ref'],'main')
            self.assertEqual(cfg['origin'],'http://100.99.1.3:8763')
            self.assertEqual(cfg['bind'],'127.0.0.1')
            self.assertTrue(cfg['tailscale_proxy'])

    def test_serve_changes_only_selected_port(self):
        with patch('cloud_launch.shutil.which',return_value='/usr/bin/tailscale'),patch('cloud_launch.subprocess.run') as run:
            run.return_value.returncode=0
            ensure_serve(8763)
            run.assert_called_once_with(['tailscale','serve','--bg','--tcp=8763','tcp://127.0.0.1:8763'],capture_output=True,text=True)

    @unittest.skipIf(os.name=='nt','POSIX lock')
    def test_exclusive_foreground_lock(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=Path(tmp)
            with foreground_lock(runtime):
                self.assertTrue((runtime/'foreground.pid').exists())
                with self.assertRaises(ValueError):
                    with foreground_lock(runtime): pass
            self.assertFalse((runtime/'foreground.pid').exists())

    @unittest.skipIf(os.name=='nt','Linux default')
    def test_server_py_runs_cloud_and_existing_sqlite(self):
        from cloud_store import CloudStore
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);data=root/'data';data.mkdir()
            store=CloudStore(data/'cloud.sqlite3')
            store.import_initial({'docs':[{'id':'existing','title':'old','html':'existing SQLite note'}]})
            with socket.socket() as sock:
                sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            path=root/'config.json'
            path.write_text(json.dumps({'bind':'127.0.0.1','port':port,'origin':f'http://127.0.0.1:{port}','data_dir':str(data),'automatic_backup':False}))
            proc=subprocess.Popen([sys.executable,'server.py','--config',str(path)],env={**os.environ,'EN_CLOUD_RUNTIME':str(root/'runtime')},stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            try:
                for _ in range(60):
                    if proc.poll() is not None: self.fail(proc.stdout.read().decode())
                    try:
                        with urlopen(f'http://127.0.0.1:{port}/login',timeout=1) as r: self.assertIn(b'EngineeringNote',r.read())
                        break
                    except OSError: time.sleep(.1)
                else: self.fail('server.py did not start')
                from urllib.request import Request
                token=(data/'token.txt').read_text().strip()
                with urlopen(Request(f'http://127.0.0.1:{port}/state',headers={'Authorization':'Bearer '+token}),timeout=2) as r:
                    self.assertEqual(json.load(r)['state']['docs'][0]['html'],'existing SQLite note')
            finally:
                proc.terminate()
                proc.communicate(timeout=10)
                self.assertFalse((root/'runtime'/'foreground.pid').exists())

if __name__=='__main__': unittest.main()
