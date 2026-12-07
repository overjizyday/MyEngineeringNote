#!/usr/bin/env bash
set -euo pipefail
umask 077
source_root=$(cd -- "$(dirname -- "$0")" && pwd -P)
export EN_CLOUD_CONFIG=${EN_CLOUD_CONFIG:-$HOME/.config/engineeringnote/config.json}
export EN_CLOUD_REPO=${EN_CLOUD_REPO:-$source_root}
runtime=${EN_CLOUD_RUNTIME:-$HOME/.local/state/engineeringnote}
mkdir -p "$runtime"
pidfile="$runtime/supervisor.pid"
log="$runtime/server.log"
current="$runtime/current"

code_root() {
    if [[ -d "$current" ]]; then (cd "$current" && pwd -P); else printf '%s\n' "$source_root"; fi
}

supervisor_pid() {
    local pid command_line
    [[ -f "$pidfile" ]] || return 1
    read -r pid <"$pidfile"
    [[ "$pid" =~ ^[0-9]+$ ]] || return 1
    command_line=$(ps -p "$pid" -o args= 2>/dev/null) || return 1
    [[ "$command_line" == *phone_server.sh*' supervise'* ]] || return 1
    printf '%s\n' "$pid"
}

supervise() {
    exec 9>"$runtime/server.lock"
    flock -n 9 || { echo '서버가 이미 실행 중입니다.'; return 0; }
    printf '%s\n' "$$" >"$pidfile"
    local child='' attempts=0 started root
    finish() {
        if [[ -n "$child" ]]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi
        rm -f -- "$pidfile"
    }
    trap 'exit 0' TERM INT
    trap finish EXIT
    while (( attempts < 8 )); do
        root=$(code_root)
        started=$SECONDS
        printf '\n%s EngineeringNote 시작\n' "$(date -Iseconds)" >>"$log"
        "$root/.venv/bin/python" "$root/cloud_server.py" >>"$log" 2>&1 9>&- &
        child=$!
        wait "$child" || true
        child=''
        if (( SECONDS-started > 180 )); then attempts=0; fi
        attempts=$((attempts+1))
        sleep "$((attempts*5))"
    done
    echo '서버 재시작 한도 초과' >>"$log"
}

case ${1:-status} in
    supervise) supervise ;;
    start)
        if supervisor_pid >/dev/null; then echo '서버가 실행 중입니다.'; exit 0; fi
        nohup bash "$source_root/phone_server.sh" supervise </dev/null >>"$log" 2>&1 &
        for ((i=0;i<15;i++)); do if supervisor_pid >/dev/null; then echo '서버 시작 요청 완료'; exit 0; fi; sleep 1; done
        echo '서버 시작 실패. 로그를 확인하세요.' >&2; exit 1
        ;;
    stop)
        if pid=$(supervisor_pid); then
            kill -TERM "$pid"
            for ((i=0;i<30;i++)); do if ! supervisor_pid >/dev/null; then exit 0; fi; sleep 1; done
            echo '서버가 종료되지 않았습니다.' >&2; exit 1
        fi
        ;;
    restart) bash "$source_root/phone_server.sh" stop; bash "$source_root/phone_server.sh" start ;;
    status) pid=$(supervisor_pid) && printf '실행 중 · PID %s\n%s\n' "$pid" "$log" || { echo '중지됨'; exit 1; } ;;
    password) root=$(code_root); exec "$root/.venv/bin/python" "$root/cloud_server.py" --set-password ;;
    http) exec python3 "$source_root/cloud_transport.py" "$EN_CLOUD_CONFIG" "${2:?갤럭시 Tailscale IP를 지정하세요.}" "${3:-8763}" ;;
    backup) root=$(code_root); exec "$root/.venv/bin/python" "$root/cloud_server.py" --backup "${2:?백업 파일 경로를 지정하세요.}" ;;
    *) echo '사용법: phone_server.sh start|stop|restart|status|password|http IP [포트]|backup 경로|supervise' >&2; exit 2 ;;
esac
