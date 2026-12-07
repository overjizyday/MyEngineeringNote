#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")" && pwd -P)
config=${EN_CLOUD_CONFIG:-$HOME/.config/engineeringnote/config.json}
umask 077
if [[ ${1:-} == termux-boot ]]; then
    debian_root=${2:-/root/MyEngineeringNote}
    [[ "$debian_root" =~ ^/[a-zA-Z0-9_./-]+$ ]] || { echo 'Debian 프로젝트는 공백 없는 절대 경로를 지정하세요.'; exit 1; }
    command -v proot-distro >/dev/null
    mkdir -p "$HOME/.termux/boot"
    boot="$HOME/.termux/boot/30-engineeringnote"
    [[ ! -e "$boot" ]] || { echo '기존 Termux:Boot 스크립트가 있습니다.'; exit 1; }
    printf '#!%s/bin/sh\ntermux-wake-lock\nexec proot-distro login debian -- bash %s/phone_server.sh supervise\n' "$PREFIX" "$debian_root" >"$boot"
    chmod 700 "$boot"
    echo 'Termux:Boot 등록 완료'
    exit
fi
if ! command -v python3 >/dev/null || ! command -v flock >/dev/null; then
    echo 'Debian에서 python3, python3-venv, util-linux를 설치하세요.' >&2
    exit 1
fi
python3 -m venv "$root/.venv"
"$root/.venv/bin/python" -m pip install -r "$root/requirements.txt"
mkdir -p "$(dirname -- "$config")"
if [[ ! -e "$config" ]]; then
    ip=${1:-${EN_CLOUD_BIND:-}}
    if [[ -z "$ip" ]]; then read -r -p '갤럭시 Tailscale IP: ' ip; fi
    "$root/.venv/bin/python" "$root/cloud_transport.py" "$config" "$ip" --template "$root/config.example.json"
fi
echo "설정 파일: $config"
echo '서버 시작 후 데이터 폴더의 token.txt를 확인하세요. 기존 비밀번호 설정은 선택 사항입니다.'
