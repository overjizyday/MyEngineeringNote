"""Shared address policy for the private server and its command-line clients."""
import argparse
import ipaddress
import json
from pathlib import Path
import ssl
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, build_opener


TAILNETS = (ipaddress.ip_network('100.64.0.0/10'), ipaddress.ip_network('fd7a:115c:a1e0::/48'))
DEFAULT_PORT = 8763


def tailnet_address(address):
    return any(address in network for network in TAILNETS)


def ip_literal(host):
    try:
        return ipaddress.ip_address(host) if isinstance(host, str) and '%' not in host else None
    except ValueError:
        return None


def http_origin(address, port):
    host = f'[{address}]' if address.version == 6 else str(address)
    return f'http://{host}' + (f':{port}' if port != 80 else '')


def server_url(value):
    value = value.strip().rstrip('/')
    if any(char.isspace() or ord(char) < 32 for char in value) or '\\' in value:
        raise ValueError('개인 서버 주소 형식이 올바르지 않습니다.')
    url = urlsplit(value)
    if not url.hostname or any(part is not None for part in (url.username, url.password)) or url.path or '?' in value or '#' in value:
        raise ValueError('개인 서버 주소에는 스킴, 호스트와 포트만 입력하세요.')
    port = url.port
    if port == 0:
        raise ValueError('서버 포트는 1~65535 사이여야 합니다.')
    if url.scheme == 'https':
        return value
    if url.scheme == 'http':
        address = ip_literal(url.hostname)
        if address is not None and (tailnet_address(address) or address.is_loopback):
            return http_origin(address, port or 80)
        if url.hostname == 'localhost':
            return 'http://localhost' + (f':{port}' if port not in (None, 80) else '')
    raise ValueError('HTTP는 Tailscale IP 또는 루프백 테스트 주소에서만 사용할 수 있습니다.')


def source_allowed(listener, source, secure):
    peer = ip_literal(source)
    if peer is None:
        return False
    if not secure:
        return peer.is_loopback if listener.is_loopback else tailnet_address(peer)
    return peer.is_loopback or tailnet_address(peer)


def direct_opener(origin, *handlers, ca=None):
    route = urlsplit(origin)

    class SameOriginRedirect(HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            target = urlsplit(newurl)
            if (target.scheme, target.netloc) != (route.scheme, route.netloc):
                raise ValueError('다른 주소로 이동하는 서버 응답을 거부했습니다.')
            return super().redirect_request(req, fp, code, msg, headers, newurl)

    options = [ProxyHandler({}), SameOriginRedirect(), *handlers]
    if route.scheme == 'https':
        options.append(HTTPSHandler(context=ssl.create_default_context(cafile=str(Path(ca).expanduser()) if ca else None)))
    return build_opener(*options)


def configure_tailnet_http(path, host, port=DEFAULT_PORT, *, template=None, serve_proxy=False, update_ref=None):
    address = ip_literal(host.strip())
    if address is None or not tailnet_address(address):
        raise ValueError('서버의 Tailscale IP를 입력하세요.')
    if not 1 <= port <= 65535:
        raise ValueError('서버 포트는 1~65535 사이여야 합니다.')
    path = Path(path).expanduser()
    source = path if path.exists() or template is None else Path(template)
    config = json.loads(source.read_text(encoding='utf-8'))
    config.update(bind='127.0.0.1' if serve_proxy else str(address),
                  origin=http_origin(address, port), port=port)
    if serve_proxy:
        config['tailscale_proxy']=True
    else:
        config.pop('tailscale_proxy',None)
    if update_ref is not None:
        config['update_ref']=update_ref
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(config, stream, indent=2, ensure_ascii=False)
            stream.write('\n')
            stream.close()
            pending.replace(path)
        finally:
            stream.close()
            pending.unlink(missing_ok=True)
    return config['origin']


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='기존 데이터를 유지하며 Tailscale HTTP 접속 주소 설정')
    parser.add_argument('config')
    parser.add_argument('ip')
    parser.add_argument('port', type=int, nargs='?', default=DEFAULT_PORT)
    parser.add_argument('--template')
    parser.add_argument('--serve-proxy',action='store_true')
    parser.add_argument('--update-ref')
    args = parser.parse_args()
    try:
        print(configure_tailnet_http(args.config, args.ip, args.port, template=args.template,
                                     serve_proxy=args.serve_proxy, update_ref=args.update_ref))
    except (ValueError, OSError) as error:
        parser.exit(1, f'{error}\n')
