#!/usr/bin/env bash
set -euo pipefail
umask 077
root=$(cd -- "$(dirname -- "$0")" && pwd -P)
export EN_CLOUD_CONFIG=${EN_CLOUD_CONFIG:-$HOME/.config/engineeringnote/config.json}
runtime=${EN_CLOUD_RUNTIME:-$HOME/.local/state/engineeringnote}
if [[ ${1:-} == --watch ]]; then
    while true; do bash "$root/update_server.sh" --auto || true; sleep 21600; done
fi
mkdir -p "$runtime/releases"
exec 8>"$runtime/update.lock"
flock -n 8 || { echo '업데이트가 이미 실행 중입니다.'; exit 1; }
current="$runtime/current"
old=$root
if [[ -d "$current" ]]; then old=$(cd "$current" && pwd -P); fi
manage() { "$old/.venv/bin/python" "$old/manage_release.py" "$EN_CLOUD_CONFIG" "$@"; }
if [[ ${1:-} == --auto && $(manage mode) != automatic ]]; then exit 0; fi
ref=$(manage ref)
git -C "$root" check-ref-format --branch "$ref" >/dev/null
git -C "$root" fetch origin "$ref"
revision=$(git -C "$root" rev-parse FETCH_HEAD)
stage="$runtime/releases/$revision"
manage status '업데이트 확인됨' "$revision"
case ${1:---check} in
    --check) git -C "$root" log -1 --format='%h %s' "$revision"; exit 0 ;;
    --auto) [[ $(manage mode) == automatic ]] || exit 0 ;;
    --apply) ;;
    *) exit 2 ;;
esac
if [[ "$old" == "$stage" ]]; then echo '이미 적용된 버전입니다.'; exit 0; fi
# Do not stop/replace the database while a foreground Python server owns the lock.
if [[ -f "$runtime/foreground.pid" ]] && ! flock -n "$runtime/server.lock" true; then
    echo 'server.py 직접 실행 서버를 Ctrl+C로 종료한 후 업데이트를 적용하세요.' >&2; exit 1
fi
manage idle
state=$(manage data)
work=$(mktemp -d "$runtime/update.XXXXXXXX")
saved="$work/cloud.sqlite3"
candidate="$work/candidate"
mkdir -p "$candidate"
git -C "$root" archive "$revision" | tar -x -C "$candidate"
python3 -m venv "$candidate/.venv"
"$candidate/.venv/bin/python" -m pip install -r "$candidate/requirements.txt"
manage snapshot "$saved"
mkdir -p "$work/test-data"
if [[ -f "$saved" ]]; then cp -- "$saved" "$work/test-data/cloud.sqlite3"; fi
python3 - "$EN_CLOUD_CONFIG" "$work" <<'PY'
import json, pathlib, sys
config=json.loads(pathlib.Path(sys.argv[1]).read_text())
work=pathlib.Path(sys.argv[2])
config['data_dir']=str(work/'test-data')
(work/'test-config.json').write_text(json.dumps(config))
PY
"$candidate/.venv/bin/python" "$candidate/cloud_server.py" --config "$work/test-config.json" --check
if [[ -f "$candidate/test_cloud.py" ]]; then (cd "$candidate" && .venv/bin/python -m unittest -q test_cloud); fi
manage idle
bash "$old/phone_server.sh" stop
previous_link=$(readlink "$current" || true)
pre="$state/pre-update-$(date +%Y%m%d-%H%M%S)"
mkdir -p "$pre"
rollback() {
    trap - ERR
    if [[ -d "$current" ]]; then bash "$current/phone_server.sh" stop || true; fi
    if [[ -f "$pre/cloud.sqlite3" ]]; then
        manage restore-db "$pre/cloud.sqlite3"
    fi
    if [[ -n "$previous_link" ]]; then ln -sfn -- "$previous_link" "$current"; else rm -f -- "$current"; fi
    manage status '업데이트 실패 · 이전 버전 복구' "$revision" || true
    rm -f -- "$state/update-maintenance"
    bash "$old/phone_server.sh" start
}
trap rollback ERR
touch -- "$state/update-maintenance"
manage snapshot "$pre/cloud.sqlite3"
bash "$old/phone_server.sh" backup "$pre/EngineeringNote-backup.zip"
if [[ ! -d "$stage" ]]; then
    mv -- "$candidate" "$stage"
fi
"$stage/.venv/bin/python" "$stage/cloud_server.py" --check
ln -sfn -- "$stage" "$current"
bash "$stage/phone_server.sh" start
manage health
manage status '업데이트 완료' "$revision"
rm -f -- "$state/update-maintenance"
trap - ERR
echo "업데이트 완료 · $revision"
