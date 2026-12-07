"""Foreground Python entry point for Chromebook/Linux cloud hosting."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

from cloud_transport import DEFAULT_PORT, configure_tailnet_http, http_origin, ip_literal, tailnet_address


def write_config(path, config):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        temp=Path(stream.name)
        try:
            json.dump(config,stream,ensure_ascii=False,indent=2)
            stream.write('\n');stream.close();temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def tailnet_ip():
    try:
        result=subprocess.run(['tailscale','ip','-4'],capture_output=True,text=True,timeout=10,check=True)
        address=ip_literal(result.stdout.strip())
        return str(address) if address and tailnet_address(address) else None
    except (OSError,subprocess.SubprocessError):
        return None


def prepare_config(path, *, host=None, port=None, data=None, discover=True):
    from cloud_server import read_config
    exists=path.exists()
    config=json.loads(path.read_text(encoding='utf-8')) if exists else {}
    # Keep the configured SQLite directory, backup retention and external destinations.
    if data is not None:
        old=Path(config.get('data_dir','~/EngineeringNote-data')).expanduser().resolve()
        new=Path(data).expanduser().resolve()
        if Path(config.get('backup_dir',old/'backups')).expanduser().resolve()==old/'backups':
            config['backup_dir']=str(new/'backups')
        config['data_dir']=str(new)
    config.setdefault('data_dir','~/EngineeringNote-data')
    config.setdefault('backup_dir',str(Path(config['data_dir']).expanduser()/'backups'))
    config.setdefault('automatic_backup',True)
    if config.get('update_ref') in (None,'dev/v0.4.0'):
        config['update_ref']='main'
    chosen=int(port if port is not None else config.get('port',DEFAULT_PORT))
    if not 1<=chosen<=65535: raise ValueError('포트는 1~65535 사이여야 합니다.')
    address=ip_literal(host) if host else None
    if host not in (None,'0.0.0.0','localhost') and not(address and (address.is_loopback or tailnet_address(address))):
        raise ValueError('개인 서버는 Tailscale 또는 루프백 주소만 사용할 수 있습니다.')
    if config.get('origin','').startswith('https://') and (host is not None or port is not None):
        raise ValueError('기존 HTTPS 설정의 주소/포트를 변경하려면 config.json을 수정하세요.')
    if not config.get('origin','').startswith('https://'):
        if host in ('127.0.0.1','localhost') and not config.get('tailscale_proxy'):
            config.update(bind='127.0.0.1',origin=http_origin(ip_literal('127.0.0.1'),chosen),port=chosen)
            config.pop('tailscale_proxy',None)
        elif address and tailnet_address(address):
            # Chromebook userspace mode needs TCP Serve even for an explicitly supplied Tailscale IP.
            config.update(bind='127.0.0.1',origin=http_origin(address,chosen),port=chosen,tailscale_proxy=True)
        elif config.get('tailscale_proxy') or not exists or host=='0.0.0.0':
            ip=tailnet_ip() if discover else None
            if ip:
                config.update(bind='127.0.0.1',origin=http_origin(ip_literal(ip),chosen),port=chosen,tailscale_proxy=True)
            elif config.get('tailscale_proxy'):
                if discover: raise ValueError('Tailscale IP를 읽지 못했습니다. Linux Tailscale 연결을 확인하세요.')
                if port is not None: raise ValueError('백업/점검 중 포트는 변경할 수 없습니다.')
            elif not exists:
                config.update(bind='127.0.0.1',origin=http_origin(ip_literal('127.0.0.1'),chosen),port=chosen)
            elif host=='0.0.0.0':
                raise ValueError('Tailscale 연결이 필요합니다. 전체 인터페이스에는 바인딩하지 않습니다.')
        elif port is not None:
            bind=ip_literal(config.get('bind','127.0.0.1'))
            if bind is None: raise ValueError('기존 바인드 주소 오류')
            config.update(port=chosen,origin=http_origin(bind,chosen))
    if not exists or config!=json.loads(path.read_text(encoding='utf-8')):
        write_config(path,config)
    return read_config(path)


def ensure_serve(port):
    # Change only EngineeringNote's TCP mapping; never reset Serve or enable Funnel.
    if not shutil.which('tailscale'): raise ValueError('Linux Tailscale CLI가 없습니다.')
    command=['tailscale','serve','--bg','--tcp='+str(port),'tcp://127.0.0.1:'+str(port)]
    result=subprocess.run(command,capture_output=True,text=True)
    if result.returncode:
        if not shutil.which('sudo'):
            raise ValueError('Tailscale Serve 설정 실패: '+result.stderr.strip())
        subprocess.run(['sudo',*command],check=True)


@contextmanager
def foreground_lock(runtime):
    runtime.mkdir(parents=True,exist_ok=True,mode=0o700)
    if os.name=='nt':
        yield
        return
    import fcntl
    with (runtime/'server.lock').open('a') as lock:
        try: fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('기존 EngineeringNote 서버가 실행 중입니다. 기존 터미널에서 Ctrl+C 또는 기존 폴더의 phone_server.sh stop으로 종료하세요.')
        marker=runtime/'foreground.pid'
        marker.write_text(str(os.getpid())+'\n')
        try: yield
        finally: marker.unlink(missing_ok=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description='EngineeringNote SQLite 개인 서버 (Ctrl+C로 종료)')
    parser.add_argument('--config',default=os.getenv('EN_CLOUD_CONFIG','~/.config/engineeringnote/config.json'))
    parser.add_argument('--host',help='기본: 기존 설정 또는 Tailscale Serve. 0.0.0.0은 안전한 Serve 모드로 처리')
    parser.add_argument('--port',type=int)
    parser.add_argument('--data',type=Path)
    parser.add_argument('--no-browser',action='store_true',help='호환용: 개인 서버는 브라우저를 자동으로 열지 않음')
    parser.add_argument('--open-browser',action='store_true',help=argparse.SUPPRESS)
    actions=parser.add_mutually_exclusive_group()
    actions.add_argument('--backup',type=Path)
    actions.add_argument('--check',action='store_true')
    actions.add_argument('--set-password',action='store_true')
    args=parser.parse_args(argv)
    path=Path(args.config).expanduser().resolve()
    runtime=Path(os.getenv('EN_CLOUD_RUNTIME','~/.local/state/engineeringnote')).expanduser()
    try:
        from cloud_server import main as serve
        with foreground_lock(runtime):
            maintenance=bool(args.backup or args.check or args.set_password)
            config=prepare_config(path,host=args.host,port=args.port,data=args.data,discover=not maintenance)
            if not maintenance and config.get('tailscale_proxy'): ensure_serve(config['port'])
            # Explicit source root prevents a legacy release symlink from selecting old code.
            os.environ['EN_CLOUD_REPO']=str(Path(__file__).resolve().parent)
            command=['--config',str(path)]
            if args.backup: command+=['--backup',str(args.backup.expanduser())]
            if args.check: command+=['--check']
            if args.set_password: command+=['--set-password']
            # SIGTERM must unwind the foreground lock just like Ctrl+C.
            def terminate(signum,frame): raise KeyboardInterrupt
            previous=signal.signal(signal.SIGTERM,terminate)
            try: serve(command)
            finally: signal.signal(signal.SIGTERM,previous)
    except KeyboardInterrupt:
        print('\nEngineeringNote 서버 종료',flush=True)
    except (ValueError,OSError,subprocess.SubprocessError) as err:
        print('EngineeringNote: '+str(err),file=sys.stderr)
        return 1
    return 0
