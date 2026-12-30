# 크롬북 Python 직접 실행 (권장)

기존 서버를 종료하고 동기화·백업한 후 `~/MyEngineeringNote`의 최신 main에서 다음을 실행하세요.

```sh
cd ~/MyEngineeringNote
.venv/bin/python server.py
```

Linux에서는 `server.py`가 SQLite 클라우드 서버를 실행합니다. 기존 `~/.config/engineeringnote/config.json`의 데이터/백업 경로와 포트(보통 8763)를 유지합니다. 업데이트 대상이 이전 `dev/v0.4.0`이면 통합된 `main`으로 전환합니다. Crostini의 Tailscale TCP Serve는 필요한 경우 현재 IP로 자동 설정하며, 다른 포트의 매핑은 변경하지 않습니다. Ctrl+C로 종료합니다. 인증 키는 실제 데이터 폴더의 `token.txt`입니다. Windows 로컬 모드는 `server.py --local`(Windows 기본값), Linux에서도 예전 JSON 모드는 `--local`로 실행 가능합니다.

이전 -v040 백그라운드 서버는 한 번만 `cd ~/MyEngineeringNote-v040 && bash phone_server.sh stop`으로 종료하세요. 새 Python 서버는 기존 감독 프로세스와 동시 실행하지 않습니다. 백업/검사는 직접 실행 서버를 종료한 뒤 `python server.py --backup ~/EngineeringNote-backup.zip`, `python server.py --check`로 실행할 수 있습니다. 기존 감독 및 자동 업데이트/롤백 스크립트는 계속 제공됩니다. 직접 실행 중에는 업데이트 적용을 거부하여 SQLite를 보호합니다. 직접 실행을 선택하면 재시작은 수동이며, 자동 재시작은 기존 감독 방식에서 제공됩니다.

# v0.4.5 PDF 복사 개선

- PDF 텍스트를 드래그해서 복사하거나 영역 인용할 때 기존 단어 사이 띄어쓰기와 추출된 실제 텍스트 줄바꿈을 유지합니다. 이미지로만 구성된 PDF의 OCR 기능은 추가하지 않았습니다.

# v0.4.4 동기화 개선

- 요청별 응답 제한 시간은 기존 12초 그대로 유지합니다.
- 전체 노트 최초 수신과 변경사항 수신을 최대 16건 및 약 256 KiB(UTF-8 JSON) 단위로 페이지 처리합니다. 도중에 다른 기기에서 수정한 내역은 전체 수신 완료 후 변경 기록으로 따라잡고, 전체 목록을 받기 전에는 현재 노트 목록과 저장 커서를 교체하지 않습니다.
- 변경사항 전송은 최대 4건, 강의 활동 기록 전송은 최대 32건 및 약 256 KiB 단위로 분할합니다. 서버 확인을 받은 요청만 기존 대기열에서 제거합니다. 하나의 노트 또는 기록이 기준보다 클 경우 저장의 원자성을 위해 해당 항목 하나를 단독 전송합니다. PDF 원본 전송과 서버의 최대 요청 용량 제한은 변경하지 않습니다.
- 서버 관리 → 서버 상태 → 서버 상태 복사로 표시된 JSON을 복사할 수 있습니다. Tailscale HTTP에서는 일반 복사 방식을 사용하고 브라우저가 숨은 복사를 막으면 직접 복사할 수 있는 텍스트를 표시합니다.

# 통합 v0.4.3 안내

기존 `~/EngineeringNote-data/cloud.sqlite3`, PDF, 캡처, 로그 및 설정을 그대로 사용합니다. `bash chromebook_server.sh`로 Tailscale 전달을 자동 설정하고 기존 포트 8763을 유지합니다. 새 인증 키는 `cat ~/EngineeringNote-data/token.txt`로 확인합니다(실제 data_dir 기준). 기존 비밀번호도 호환됩니다. Bearer 인증은 주소 등록을 요구하지 않지만 네트워크 출발지 제한은 유지됩니다. Windows 로컬 모드는 기존 main의 서버를 유지합니다. Ctrl+Shift+S는 현재 강의 ZIP, 사이드바는 전체 백업입니다.

# EngineeringNote v0.4.2 개인 서버

Windows 로컬 모드는 기존 `server.py`와 `%LOCALAPPDATA%/EngineeringNote-v0.1`을 씁니다. 개인 서버는 갤럭시의 Debian에서 `cloud_server.py`를 실행합니다. 둘의 데이터 폴더를 분리하세요.

## 기본 접속 방식과 보안

- 기본 방식은 **Tailscale 전용 HTTP**입니다. 양쪽 기기에서 Tailscale을 연결하고 `http://서버IP:8763`을 열어 비밀번호를 입력합니다. 서버나 접속 기기에 인증서를 설치할 필요가 없습니다. IPv6 주소는 `http://[서버IPv6]:8763`처럼 대괄호로 감쌉니다.
- HTTP 서버는 지정한 Tailscale IP에 바인딩하고 소켓의 실제 출발지가 Tailscale 범위인지 검사합니다. 루프백은 로컬 테스트에 사용합니다. Tailnet 접근 정책에서 승인한 기기에만 8763 포트를 허용하세요. [Tailscale IP 범위](https://tailscale.com/docs/reference/reserved-ip-addresses)
- 비밀번호 해시, 서버 세션, Host·Origin 검사, CSRF 토큰과 로그인 제한은 두 모드 모두 적용됩니다. HTTP 쿠키는 `HttpOnly`, `SameSite=Strict`와 호스트 전용 범위를 씁니다. `Secure`는 HTTPS에서 적용합니다. 두 방식의 세션을 분리하므로 주소를 바꾼 후에는 기존 비밀번호로 다시 로그인합니다. [브라우저 쿠키 정책](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Set-Cookie)
- WireGuard는 Tailscale 기기 간 트래픽을 암호화합니다. 브라우저는 HTTP를 안전한 컨텍스트로 분류하지 않으며 TLS로 서버 인증서를 검증하지 않습니다. VPN 밖의 경로나 신뢰하지 않는 프록시를 거치면 비밀번호와 세션이 노출될 수 있습니다. 서버는 Tailscale 주소에서만 사용하고 라우터 포트포워딩과 Funnel 설정을 두지 않습니다. [Tailscale 암호화](https://tailscale.com/docs/concepts/tailscale-encryption) · [브라우저 보안 컨텍스트](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts)

## HTTPS 선택 사항

브라우저의 보안 컨텍스트가 필요하면 구성 파일의 `origin`을 인증서 SAN과 일치하는 `https://호스트:포트`로 바꾸고, `port`, `cert`, `key`를 맞춘 뒤 `bash phone_server.sh restart`를 실행합니다. 공인 인증서 또는 신뢰하는 개인 CA로 서명한 인증서를 사용할 수 있습니다. 공식 Android Tailscale 앱 환경에서는 Tailscale 인증서 CLI나 Serve를 전제로 하지 않습니다. [Tailscale CLI 지원 범위](https://tailscale.com/docs/reference/tailscale-cli) · [Tailscale HTTPS](https://tailscale.com/docs/how-to/set-up-https-certificates)

개인 CA를 사용하는 경우 신뢰할 수 있는 PC에서 아래 예시처럼 서버 인증서를 발급할 수 있습니다. `DNS:` 값은 브라우저에서 열 실제 이름으로 바꿉니다. URL에 IP를 쓰는 경우 확장 파일에 `DNS:` 대신 `IP:`와 실제 IP를 사용합니다. `local-ca.key`는 발급 PC에 보관합니다.

```sh
umask 077
openssl req -x509 -newkey rsa:3072 -sha256 -days 1825 -keyout local-ca.key -out local-ca.crt -subj '/CN=EngineeringNote personal CA' -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign'
openssl req -new -newkey rsa:2048 -noenc -keyout server.key -out server.csr -subj '/CN=engineeringnote.example'
printf '%s\n' 'subjectAltName=DNS:engineeringnote.example' 'extendedKeyUsage=serverAuth' > server.ext
openssl x509 -req -in server.csr -CA local-ca.crt -CAkey local-ca.key -CAcreateserial -out server.crt -days 365 -sha256 -extfile server.ext
```

서버에는 서버 인증서·키를 설치하고 각 접속 기기에는 `local-ca.crt`만 신뢰 등록합니다. Windows는 신뢰할 수 있는 루트 인증 기관, Android는 보안 설정의 CA 인증서 설치 항목을 사용합니다. 브라우저에 인증서 오류가 표시되는 동안에는 오프라인 기능을 사용할 수 없습니다. 갱신할 때는 같은 CA로 `server.crt`를 다시 발급하고 파일 교체 후 재시작합니다.

## 크롬북 Linux 개발 환경 (penguin / Crostini)

Tailscale이 userspace-networking 모드라면 Tailscale IP에 직접 바인딩할 수 없습니다.
이 경우 Tailscale Serve의 전용 TCP 전달을 사용합니다. 기존 데이터 폴더와 비밀번호는 유지합니다.
Linux 환경의 Tailscale에 로그인하고, 기존 체크아웃에서 다음을 실행합니다.

```sh
cd ~/MyEngineeringNote-v040
git pull --ff-only
bash chromebook_server.sh
```

처음 설치하는 경우 기존 Debian 설치 단계의 `install_phone.sh`를 먼저 실행합니다(비밀번호 설정은 선택 사항)
(Termux/proot-distro 단계는 크롬북에서 생략). 위 스크립트는 현재 Tailscale IPv4를 자동으로 읽고,
서버를 127.0.0.1에만 바인딩하며, 기존 포트를 Tailscale Serve로 전달합니다.
별도 포트는 `bash chromebook_server.sh 8765`처럼 지정할 수 있습니다.
기존 설정의 데이터/백업 경로와 비밀번호 파일은 변경하지 않으며 업데이트 대상은 현재 서버 개발 브랜치로 설정합니다.
스크립트에 표시된 HTTP 주소를 **다른 Tailscale 연결 기기**에서 열어 확인하세요.

Host·Origin·CSRF·비밀번호 검사는 유지됩니다. TCP 프록시의 소켓 출발지는 루프백이므로
서버는 접속자별 Tailscale IP를 직접 구분하지 못합니다(로그인 제한도 공유됩니다).
Tailnet 접근 정책으로 승인한 기기에만 해당 포트를 허용하고 Funnel이나 외부 포트 개방은 사용하지 마세요.
스크립트는 로컬 백엔드 응답을 점검하지만 다른 기기의 실제 접속과 ChromeOS 절전/종료 이후 동작은 별도 확인이 필요합니다.
`bash phone_server.sh stop`으로 앱을 중지할 수 있고, TCP 전달 자체를 해제하려면
`sudo tailscale serve --tcp=8763 off`를 실행하세요(다른 포트를 사용했다면 해당 포트 지정).

## 갤럭시 설치

Termux에서 Debian을 엽니다. 기존 갤럭시 서버가 있다면 먼저 별도의 백업을 복사해 보관하고, 개발 브랜치를 현재 운영 폴더와 다른 곳에 받습니다. 새 클라우드 서버의 설정과 파일 검증이 완료될 때까지 기존 프로세스는 그대로 유지합니다.

```sh
proot-distro login debian
git clone --branch main --single-branch https://github.com/overjizyday/MyEngineeringNote.git ~/MyEngineeringNote-v040
cd ~/MyEngineeringNote-v040
bash install_phone.sh
```

Debian에 `python3`, `python3-venv`, `git`, `util-linux`, `ca-certificates`가 필요합니다. PyMuPDF는 기존과 같은 1.26.7을 설치합니다. 최초 실행 시 설치 도구가 갤럭시의 Tailscale IP를 묻고 `~/.config/engineeringnote/config.json`에 기본 HTTP 설정을 생성합니다. 기존 설정 파일이 있으면 보존합니다. 예제 JSON을 직접 복사한 경우 `TAILSCALE_IP`를 실제 주소로 바꾸세요.

| 항목 | 값 |
| --- | --- |
| `bind` | 갤럭시의 Tailscale IP. `EN_CLOUD_BIND`로 덮어쓸 수 있습니다. |
| `origin` | 기본 `http://서버IP:8763`. HTTP에서는 `bind`의 IP와 리스닝 포트가 일치해야 합니다. `EN_CLOUD_ORIGIN`으로 덮어쓸 수 있습니다. |
| `port` | 개인 서버 기본 8763. Windows 로컬 모드는 기존 8764를 사용합니다. |
| `cert`, `key` | HTTPS를 선택한 경우에만 서버 인증서 체인과 키를 지정합니다. |
| `tls_ca` | 개인 CA로 HTTPS를 구성할 때 업데이트 확인에 쓸 CA 루트입니다. HTTP에서는 사용하지 않습니다. |
| `data_dir` | 기존에 쓰던 갤럭시 데이터 폴더 또는 병행 검증용 복제 폴더 |
| `backup_dir`, `external_backup_dir` | 백업 폴더와 선택적 외부 마운트 경로 |

`data_dir`에 기존 `notes.json`이 있으면 클라우드가 최초에만 읽어 SQLite로 이전합니다. 기존 `notes.json`과 자산은 계속 보관됩니다. 이전 서버와 새 서버가 같은 실제 데이터 폴더에 동시에 쓰지 않게 하세요. 실제 전환 시에는 기존 갤럭시 프로세스를 종료하고, 새 버전의 `data_dir`을 실제 폴더로 맞춰 시작합니다.

```sh
# 기존 비밀번호 호환이 필요할 때만: bash phone_server.sh password
bash phone_server.sh start
bash phone_server.sh status
```

Tailscale을 연결한 후 브라우저에서 `http://서버IP:8763`에 접속하고 비밀번호로 로그인합니다. Windows는 `Start_EngineeringNote.bat cloud`에서 같은 주소를 입력할 수 있습니다.

## 기존 v0.4.0을 HTTP로 전환

먼저 기존 주소를 열어 대기 중인 초안을 동기화한 뒤, v0.4.1 변경이 포함된 코드로 갱신합니다. 해당 변경을 원격 개발 브랜치에 올린 후에는 일반 Git 체크아웃에서 아래 명령을 사용할 수 있습니다. 릴리스 전환 도구가 설치한 환경이라면 기존 HTTPS가 동작하는 동안 `update_ref`를 갱신된 브랜치로 설정하고 `bash update_server.sh --apply`로 실행 버전을 먼저 적용합니다.

```sh
# 일반 Git 체크아웃의 코드 갱신
bash phone_server.sh stop
git fetch origin main
git merge --ff-only origin/main
```

이전에 릴리스 전환 도구를 사용했고 예전 HTTPS에 접속할 수 없다면, 갱신한 원본 체크아웃에 `.venv/bin/python`이 있는지 확인한 뒤 서버를 중지하고 `$EN_CLOUD_RUNTIME/current` 링크를 다른 이름으로 옮길 수 있습니다. `EN_CLOUD_RUNTIME` 미지정 시 기본 위치는 `~/.local/state/engineeringnote/current`입니다. 이때 릴리스 폴더는 보관되며 시작 스크립트가 현재 체크아웃과 기존 가상환경을 사용합니다.

다음 명령의 `100.x.y.z`를 S22에 표시되는 실제 Tailscale IP로 바꾸세요. `http` 명령은 설정 파일의 바인드, 접속 주소, 리스닝 포트만 변경합니다. 기존 데이터 경로, SQLite, 노트, PDF, 비밀번호 해시와 백업은 계속 사용하므로 설치나 비밀번호 설정을 반복할 필요가 없습니다. 부팅이나 감독 스크립트가 주소 환경변수를 설정한 경우 그곳에서도 기존 값을 제거하거나 새 주소로 바꿉니다.

```sh
unset EN_CLOUD_BIND EN_CLOUD_ORIGIN
bash phone_server.sh http 100.x.y.z
bash phone_server.sh restart
```

예전 HTTPS 주소에 보관된 미전송 초안은 브라우저에서 별도 사이트 데이터로 취급합니다. 전환 전에 동기화해 서버에 저장하세요.

다른 포트를 쓰려면 IP 뒤에 포트를 추가하세요. 예를 들어 `bash phone_server.sh http 100.x.y.z 8765`로 설정한 경우 접속 주소와 Tailnet 접근 정책에도 8765를 사용합니다. 앱 로그에서 Tailscale IP에 바인딩할 수 없다고 표시되면 갤럭시의 Tailscale 연결과 표시된 IP를 확인합니다.

## 필기, 동기화, 오프라인

온라인 자동 저장은 마지막 입력 약 750ms 후에 시작하며, 입력이 계속되면 약 4초마다 중간 저장합니다. 초안은 서버 전송 전에 IndexedDB에 보관됩니다. 앞선 저장 응답을 기다리는 동안 쓴 내용은 해당 응답의 revision을 기준으로 이어서 전송합니다.

**서버 관리 → 충돌 복사본 비교·정리**에서 원본과 복사본의 내용·수정 시각·이력을 비교하고, 원하는 시점의 내용을 새 복구 복사본으로 저장할 수 있습니다. 제목을 제외한 노트 데이터가 같은 경우 표시하며, 사용자가 선택하고 확인한 복사본만 삭제합니다.

노트와 폴더는 기존 ID를 유지합니다. SQLite WAL에 노트·폴더·선택된 설정의 버전, 삭제 이력, 요청 ID, 변경 이력과 인증 세션을 저장합니다. PDF와 캡처는 기존 내용 해시 파일, 강의 기록은 JSONL을 씁니다.

전면에서는 약 3초, 백그라운드에서는 약 20초 간격으로 마지막 변경 번호 이후의 데이터만 조회합니다. 오래 열어두는 HTTP 연결 없이 모바일 일시중단 뒤에도 재개할 수 있도록 증분 폴링을 선택했습니다. 필기 중에는 현재 DOM과 커서를 유지하고 다른 노트는 갱신합니다. 같은 노트의 충돌은 원본을 유지하고 복사본을 만들며, 삭제·설정 충돌의 시도는 이력에 남깁니다. 이력에서 이전 내용을 새 복사본으로 꺼낼 수 있습니다.

노트와 대기 중인 변경 및 활동 기록은 브라우저가 허용하는 경우 기기의 IndexedDB에 보관합니다. 서버 확인 이후에만 대기열에서 제거하며 연결이 돌아오면 자동으로 다시 전송합니다. HTTP에서도 열린 탭의 필기를 계속하고 대기 변경을 보존할 수 있습니다. 다만 HTTP에서는 Service Worker를 사용하지 않으므로 연결이 끊긴 채 탭을 새로 열거나 새로고침하면 앱 화면을 불러올 수 없습니다. 연결을 복구하면 이 주소에 보관된 대기 변경을 다시 읽습니다. HTTPS에서는 Service Worker가 화면 파일을 캐시한 후 오프라인 새로고침도 지원합니다. [브라우저 보안 컨텍스트](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts)

저장 상태와 마지막 서버 확인 시각은 상단에서 확인할 수 있습니다. 페이지를 벗어날 때 IndexedDB 저장이 끝나기 전의 미전송 변경도 브라우저가 허용하면 로컬 저장소에 별도로 기록합니다. IndexedDB가 막혀 있어도 온라인 동기화는 계속됩니다. HTTP에서 브라우저 파일 저장 선택기를 쓸 수 없는 경우 일반 다운로드를 사용합니다. 사이트 데이터 삭제, 저장공간 부족 또는 브라우저 강제 종료 시에는 초안이 유실될 수 있습니다.

오프라인에서는 내려받은 필기 내용과 수식 편집을 지원합니다. PDF 원본·렌더 타일·캡처 이미지 파일은 앱 캐시에 저장하지 않습니다. 필요한 PDF 원본은 연결된 상태에서 명시적으로 다운로드하세요. PDF 자료 추가, 새 이미지 저장과 서버 관리는 연결이 필요합니다.

## Windows 자료 이전

이전 전 최신 필기가 로컬 서버에 저장됐는지 확인하세요. 서버는 기존 데이터에 병합하며 동일 ID의 서로 다른 노트는 충돌 복사본으로 보관합니다. 기존 Windows 자료를 삭제하지 않습니다.

```powershell
.\.venv\Scripts\python.exe .\migrate_local_data.py
```

주소와 인증 키 또는 기존 비밀번호를 묻습니다. Tailscale을 연결하고 `http://서버IP:8763`을 입력하면 인증서 없이 이전합니다. HTTPS에 개인 CA를 사용하는 경우 `--ca`를 지정할 수 있습니다. 다른 노트 폴더는 `--data`로 지정합니다. 이전 직전 Windows ZIP과 서버 ZIP을 각각 생성하며, 서버는 수신 자산을 검증하고 CLI는 노트·PDF 개수와 각 파일의 SHA-256을 확인합니다. 브라우저의 **서버 관리 → ZIP 이전·복원**에서도 기존 ZIP을 병합할 수 있습니다.

## 자동 실행 및 운영

Termux와 같은 배포처에서 Termux:Boot를 설치하고 한 번 실행합니다. Termux에서 다음을 등록합니다. 인수는 **Debian 안에서의 절대 경로**입니다. [Termux:Boot 공식 안내](https://github.com/termux/termux-boot)

```sh
bash <Termux에서_보이는_설치_스크립트_경로>/install_phone.sh termux-boot /root/MyEngineeringNote
```

Boot 스크립트는 `termux-wake-lock` 후 Debian 안에서 감시 프로세스를 실행합니다. 아직 VPN 주소가 준비되지 않은 경우 간격을 늘려 제한된 횟수만 재시도합니다. Android 앱 설정에서 Termux, Termux:Boot, Tailscale의 백그라운드 동작과 배터리 제한을 확인하세요. Android 최초 잠금 해제 전에는 앱의 사용자 데이터 접근과 실행이 지연될 수 있습니다. Android의 재부팅과 실제 Tailscale 접근 검증은 기기에서 별도로 해야 합니다.

```sh
bash phone_server.sh status
bash phone_server.sh restart
bash phone_server.sh stop
bash phone_server.sh start
```

서버 로그는 `~/.local/state/engineeringnote/server.log`입니다. 관리자 화면에서는 접속 상태, 최근 동기화, 버전, 디스크, 최근 백업 및 오류 유형을 볼 수 있습니다.

## 백업과 업데이트

갤럭시를 v0.4.2로 올리려면 현재 서버 설정 JSON의 `update_ref`를 `"main"`으로 설정하고 아래 명령을 실행하세요. 편집기에서 대기 중인 변경이 동기화된 것을 확인한 후 탭을 닫습니다. 기존 데이터 경로와 비밀번호, Tailscale HTTP 주소와 포트는 그대로 사용합니다.

자동 백업은 하루 한 번 ZIP과 같은 시점의 SQLite 이력 스냅샷을 검사하고 기본값으로 일간 7일, 주간 4주, 월간 6개월을 유지합니다. 별도의 PC 마운트나 외장 저장장치를 `external_backup_dir`로 지정하면 두 파일을 검증해 복사합니다. 마운트를 사용할 수 없는 경우 서버 관리 화면의 백업 결과를 확인하세요. `backup_interval_hours`와 `backup_check_seconds`로 생성 주기와 정기 검사 간격을, `*_keep`으로 보존 범위를 조정할 수 있습니다. 운영 서버에서의 수동 백업은 관리자 화면을 사용합니다. `bash phone_server.sh backup 경로.zip`은 서버를 중지한 상태의 점검·이전에 사용합니다. 기존 ZIP 형식은 브라우저에서 병합 복원합니다. 이력 스냅샷으로 기기 전체를 복구할 때는 새 데이터 폴더로 ZIP을 풀고, 같은 명칭의 SQLite 파일을 그 폴더의 `cloud.sqlite3`로 복사한 뒤 비밀번호를 새로 설정합니다. 현재 운영 데이터에 이력 스냅샷을 덮어쓰면 복사 시점 뒤의 변경이 사라질 수 있으므로 복제 폴더에서 확인하세요.

```sh
bash update_server.sh --check
bash update_server.sh --apply
```

갤럭시에서 초기 v0.4 전환은 검증한 브랜치의 **별도 코드 체크아웃**에서 진행합니다. 업데이트 도구의 기본 대상은 `main`이며 필요하면 구성의 `update_ref`를 검증된 브랜치로 설정하세요. 도구는 원격 커밋을 별도 폴더에 풀고 의존성, 복제 데이터, 테스트로 확인합니다. 최근 2분에 동기화한 편집기가 있으면 적용을 중단합니다. 종료 후 기존 ZIP과 SQLite 스냅샷을 만들고 새 서버의 설정된 HTTP 또는 HTTPS 주소를 확인합니다. 상태 확인에 실패하면 이전 코드와 DB를 복구합니다. 기본값은 수동 적용입니다. 자동 적용을 원할 때 `update_mode`를 `automatic`으로 바꾸고 별도 Termux 작업에서 `bash update_server.sh --watch`를 실행합니다. `--watch`는 6시간 간격으로 같은 검사 경로를 실행합니다.

실제 갤럭시에서 첫 배포 전에 별도 포트·복제 데이터로 두 Tailscale 기기의 로그인과 동기화, 중지·복구, 재부팅 후 자동 시작을 확인하세요. HTTPS를 선택한 경우 인증서 신뢰도 확인합니다.

## 서버 터미널 로그

페이지 접속, 로그인 성공/실패, 인증, 노트 저장, 파일 전송, 백업 및 오류를 표시합니다. 성공한 주기적 동기화 조회, 상태 확인, PDF 렌더링 및 정적 파일 요청은 생략합니다. 동일한 백그라운드 오류는 1분에 한 번 표시합니다. 토큰·비밀번호·필기 내용·URL 쿼리는 기록하지 않으며 Tailscale Serve 뒤에서는 실제 TCP 상대가 127.0.0.1로 표시될 수 있습니다.

Ctrl+Shift+S 또는 사이드바 '현재 강의 내보내기'에서 현재 강의 ZIP/HTML/LaTeX/텍스트를 선택합니다. Tailscale HTTP에서도 일반 다운로드로 저장되며, HTTPS에서는 지원하는 경우 파일 저장 대화상자를 사용합니다. 전체 백업은 별도 버튼입니다.

## 이산구조 명령어 및 PDF 텍스트 복사

명령어 사전 또는 슬래시 검색에서 `이산구조` (또는 `discrete`)를 입력하면 논리·증명부터 집합, 알고리즘, 정수론, 귀납·점화식, 관계, 그래프 관련 명령어를 한 번에 찾을 수 있습니다. 기존 명령어도 그대로 동작합니다.

- 명제 논리: `/and`, `/or`, `/not`, `/xor`, `/conditional`, `/biconditionalarrow`, `/equiv`, `/true`, `/false`
- 편집 가능한 명제·진리표: `/implication`, `/biconditional`, `/truthtable`, `/truthtable3`, `/forallstatement`, `/existsstatement`, `/nestedquantifier`, `/inference`
- 집합·함수: `/cardinality`, `/powerset`, `/cartesianproduct`, `/complement`, `/floor`, `/ceil`
- 알고리즘·정수론: `/bigO`, `/bigOmega`, `/bigTheta`, `/mod`, `/congruence`, `/divisionalgorithm`, `/lcm`, `/crt`
- 귀납·점화식·관계·그래프: `/induction`, `/recurrence`, `/inclusionexclusion`, `/equivclass`, `/relationpair`, `/graph`, `/graphpath`, `/degreeof`

Tab으로 명령어를 확정하고 입력 칸을 이동하면서 수정할 수 있습니다. 진리표는 T/F 조합이 미리 들어가며 결과 열은 직접 채우는 방식입니다.

PDF에 실제 공백 문자가 없어도 눈에 보이는 한글 어절 간격이 있다면 위치 기반으로 복원해 선택 복사와 텍스트 인용에 적용합니다. PDF 파일 자체는 변경하지 않습니다. 텍스트 레이어가 없는 스캔 이미지는 OCR 없이 복사할 수 없으며, 특수 글꼴이나 복잡한 읽기 순서에서는 추출이 완벽하지 않을 수 있습니다.
