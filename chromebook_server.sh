#!/usr/bin/env bash
# Chromebook Crostini / Tailscale userspace TCP forwarding.
set -euo pipefail
umask 077
cd -- "$(dirname -- "$0")"
export EN_CLOUD_CONFIG=${EN_CLOUD_CONFIG:-$HOME/.config/engineeringnote/config.json}
unset EN_CLOUD_BIND EN_CLOUD_ORIGIN
if [[ ! -f "$EN_CLOUD_CONFIG" || ! -x .venv/bin/python ]]; then
    echo '먼저 bash install_phone.sh "$(tailscale ip -4)" 및 bash phone_server.sh password를 실행하세요.' >&2
    exit 1
fi
runtime=${EN_CLOUD_RUNTIME:-$HOME/.local/state/engineeringnote}
if [[ -d "$runtime/current" ]]; then
    echo '별도 릴리스 실행 경로가 활성화되어 있습니다. 현재 체크아웃을 사용하도록 전환 후 다시 실행하세요.' >&2
    exit 1
fi
ip=$(tailscale ip -4)
port=${1:-$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("port",8763))' "$EN_CLOUD_CONFIG")}
python3 - "$ip" "$port" <<'PY'
import ipaddress, sys
if (ipaddress.ip_address(sys.argv[1]) not in ipaddress.ip_network('100.64.0.0/10')
        or not 1 <= int(sys.argv[2]) <= 65535):
    raise SystemExit('Tailscale IPv4 또는 포트를 확인하세요.')
PY
bash phone_server.sh stop
cp -n -- "$EN_CLOUD_CONFIG" "$EN_CLOUD_CONFIG.before-chromebook"
origin=$(python3 cloud_transport.py "$EN_CLOUD_CONFIG" "$ip" "$port" --serve-proxy --update-ref dev/v0.4.0)
# Only private Serve, never Funnel. No PROXY protocol header: HTTP expects raw TCP.
sudo tailscale serve --bg --tcp="$port" "tcp://127.0.0.1:$port"
bash phone_server.sh start
.venv/bin/python manage_release.py "$EN_CLOUD_CONFIG" health
echo "EngineeringNote 로컬 서버 응답 확인 완료"
echo "다른 Tailscale 기기에서 접속: $origin"
