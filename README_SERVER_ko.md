# EngineeringNote v0.4.0 개인 서버

Windows 로컬 모드는 기존 `server.py`와 `%LOCALAPPDATA%/EngineeringNote-v0.1`을 씁니다. 개인 서버는 갤럭시의 Debian에서 `cloud_server.py`를 실행합니다. 둘의 데이터 폴더를 분리하세요.

## 구조와 접근

- 서버는 설정된 Tailscale 주소로만 리스닝합니다. 루프백은 같은 기기에서의 테스트용입니다. Tailnet 접근 정책에서 본인의 승인 기기에만 서버 포트를 열어 주세요. 라우터 포트포워딩과 Tailscale Funnel은 사용하지 않습니다.
- Tailscale 연결 자체와 브라우저가 신뢰하는 HTTPS는 별개입니다. 공식 Android 앱은 Tailscale CLI를 지원하지 않습니다. Termux와 PRoot에 `tailscale serve`, `tailscale cert` 또는 systemd가 있다고 가정하지 않습니다. [Tailscale CLI 지원 범위](https://tailscale.com/docs/reference/tailscale-cli) · [Tailscale HTTPS](https://tailscale.com/docs/how-to/set-up-https-certificates)
- 권장 구성은 개인 CA가 서명한 TLS 인증서를 앱 서버에 직접 설정하는 방식입니다. 서버 이름 또는 주소는 인증서 SAN과 브라우저 URL에 일치해야 합니다. 개인 CA의 **공개 루트 인증서만** Windows·Android·태블릿에 신뢰 등록하세요. iOS는 프로파일 설치 후 인증서 신뢰 설정에서 루트의 전체 신뢰를 켭니다. 서버 개인 키와 CA 개인 키는 접속 기기로 복사하지 않습니다. [Apple 인증서 신뢰 설정](https://support.apple.com/en-us/102390)
- 인증서가 만료되기 전에 같은 이름 또는 주소로 갱신하고 인증서·키 파일을 교체한 뒤 `bash phone_server.sh restart`를 실행합니다. 공개 신뢰 인증서를 이미 발급받는 별도 방식이 있다면 같은 `cert`·`key` 설정을 사용할 수 있습니다. 앱에서 TLS 오류를 우회하는 설정은 두지 않습니다.
- 클라우드는 PBKDF2 해시, 서버 세션, HttpOnly/SameSite 쿠키, Host·Origin·요청 토큰 검사, 로그인 제한을 사용합니다. 단일 소유자 계정이 관리 권한을 갖습니다. 계정 비밀번호 변경은 서버 콘솔에서 실행하며 기존 세션은 폐기됩니다.

개인 CA를 사용하는 경우 신뢰할 수 있는 PC에서 아래 예시처럼 서버 인증서를 발급할 수 있습니다. `DNS:` 값은 브라우저에서 열 실제 이름으로 바꿉니다. URL에 IP를 쓰는 경우 확장 파일에 `DNS:` 대신 `IP:`와 실제 IP를 사용합니다. `local-ca.key`는 발급 PC에 보관합니다.

```sh
umask 077
openssl req -x509 -newkey rsa:3072 -sha256 -days 1825 -keyout local-ca.key -out local-ca.crt -subj '/CN=EngineeringNote personal CA' -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign'
openssl req -new -newkey rsa:2048 -noenc -keyout server.key -out server.csr -subj '/CN=engineeringnote.example'
printf '%s\n' 'subjectAltName=DNS:engineeringnote.example' 'extendedKeyUsage=serverAuth' > server.ext
openssl x509 -req -in server.csr -CA local-ca.crt -CAkey local-ca.key -CAcreateserial -out server.crt -days 365 -sha256 -extfile server.ext
```

서버에는 서버 인증서·키를 설치하고 각 접속 기기에는 `local-ca.crt`만 신뢰 등록합니다. Windows는 신뢰할 수 있는 루트 인증 기관, Android는 보안 설정의 CA 인증서 설치 항목을 사용합니다. 브라우저에 인증서 오류가 표시되는 동안에는 오프라인 기능을 사용할 수 없습니다. 갱신할 때는 같은 CA로 `server.crt`를 다시 발급하고 파일 교체 후 재시작합니다.

## 갤럭시 설치

Termux에서 Debian을 엽니다. 기존 갤럭시 서버가 있다면 먼저 별도의 백업을 복사해 보관하고, 개발 브랜치를 현재 운영 폴더와 다른 곳에 받습니다. 새 클라우드 서버의 설정과 파일 검증이 완료될 때까지 기존 프로세스는 그대로 유지합니다.

```sh
proot-distro login debian
git clone --branch dev/v0.4.0 --single-branch https://github.com/overjizyday/MyEngineeringNote.git ~/MyEngineeringNote-v040
cd ~/MyEngineeringNote-v040
bash install_phone.sh
```

Debian에 `python3`, `python3-venv`, `git`, `util-linux`, `ca-certificates`가 필요합니다. PyMuPDF는 기존과 같은 1.26.7을 설치합니다. `~/.config/engineeringnote/config.json`에 아래 항목을 실제 로컬 값으로 편집합니다.

| 항목 | 값 |
| --- | --- |
| `bind` | 갤럭시의 Tailscale IP. `EN_CLOUD_BIND`로 덮어쓸 수 있습니다. |
| `origin` | 인증서와 동일한 HTTPS 이름 또는 IP와 포트. `EN_CLOUD_ORIGIN`으로 덮어쓸 수 있습니다. |
| `port` | 기본 8764. 운영 중인 서버와 병행 검증할 때는 별도 포트를 사용합니다. |
| `cert`, `key` | 서버 인증서 체인과 개인 키의 실제 경로 |
| `tls_ca` | 업데이트 상태 확인에 사용할 개인 CA 루트 파일. 공인 CA이면 `null` |
| `data_dir` | 기존에 쓰던 갤럭시 데이터 폴더 또는 병행 검증용 복제 폴더 |
| `backup_dir`, `external_backup_dir` | 백업 폴더와 선택적 외부 마운트 경로 |

`data_dir`에 기존 `notes.json`이 있으면 클라우드가 최초에만 읽어 SQLite로 이전합니다. 기존 `notes.json`과 자산은 계속 보관됩니다. 이전 서버와 새 서버가 같은 실제 데이터 폴더에 동시에 쓰지 않게 하세요. 실제 전환 시에는 기존 갤럭시 프로세스를 종료하고, 새 버전의 `data_dir`을 실제 폴더로 맞춰 시작합니다.

```sh
bash phone_server.sh password
bash phone_server.sh start
bash phone_server.sh status
```

브라우저에서 설정한 HTTPS 주소를 열고 비밀번호로 로그인합니다. Windows는 `Start_EngineeringNote.bat cloud`, 스마트폰·태블릿은 같은 주소를 브라우저에서 엽니다. 보안 컨텍스트와 IndexedDB가 가능한 브라우저를 사용하세요.

## 필기, 동기화, 오프라인

노트와 폴더는 기존 ID를 유지합니다. SQLite WAL에 노트·폴더·선택된 설정의 버전, 삭제 이력, 요청 ID, 변경 이력과 인증 세션을 저장합니다. PDF와 캡처는 기존 내용 해시 파일, 강의 기록은 JSONL을 씁니다.

전면에서는 약 3초, 백그라운드에서는 약 20초 간격으로 마지막 변경 번호 이후의 데이터만 조회합니다. 오래 열어두는 HTTP 연결 없이 모바일 일시중단 뒤에도 재개할 수 있도록 증분 폴링을 선택했습니다. 필기 중에는 현재 DOM과 커서를 유지하고 다른 노트는 갱신합니다. 같은 노트의 충돌은 원본을 유지하고 복사본을 만들며, 삭제·설정 충돌의 시도는 이력에 남깁니다. 이력에서 이전 내용을 새 복사본으로 꺼낼 수 있습니다.

한 번 온라인으로 연 앱의 화면 파일을 Service Worker가 캐시합니다. 노트와 대기 중인 변경 및 활동 기록은 기기의 IndexedDB에 있으며 서버 확인 이후에만 대기열에서 제거됩니다. 재연결하면 자동으로 다시 전송합니다. 저장 상태와 마지막 서버 확인 시각은 상단 상태 표시에서 확인할 수 있습니다. 브라우저의 사이트 데이터 삭제, 저장공간 부족, 기기 강제 종료 직전의 아직 기록되지 않은 입력은 브라우저 저장 자체의 제약을 받습니다. 공유 기기에서는 로그인 상태와 브라우저 프로필을 관리하고, 로그아웃 전 대기 변경을 동기화하세요.

오프라인에서는 내려받은 필기 내용과 수식 편집을 지원합니다. PDF 원본·렌더 타일·캡처 이미지 파일은 앱 캐시에 저장하지 않습니다. 필요한 PDF 원본은 연결된 상태에서 명시적으로 다운로드하세요. PDF 자료 추가, 새 이미지 저장과 서버 관리는 연결이 필요합니다.

## Windows 자료 이전

이전 전 최신 필기가 로컬 서버에 저장됐는지 확인하세요. 서버는 기존 데이터에 병합하며 동일 ID의 서로 다른 노트는 충돌 복사본으로 보관합니다. 기존 Windows 자료를 삭제하지 않습니다.

```powershell
.\.venv\Scripts\python.exe .\migrate_local_data.py
```

주소와 비밀번호를 묻습니다. 개인 CA 파일을 명시하려면 `--ca`를 사용하세요. 다른 노트 폴더를 쓰는 경우 `--data`를 지정할 수 있습니다. 이전 직전 Windows ZIP과 서버 ZIP을 각각 생성하며, 서버는 수신 자산을 검증하고 CLI는 노트·PDF 개수와 각 파일의 SHA-256을 확인합니다. 브라우저의 **서버 관리 → ZIP 이전·복원**에서도 기존 ZIP을 병합할 수 있습니다.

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

자동 백업은 하루 한 번 ZIP과 같은 시점의 SQLite 이력 스냅샷을 검사하고 기본값으로 일간 7일, 주간 4주, 월간 6개월을 유지합니다. 별도의 PC 마운트나 외장 저장장치를 `external_backup_dir`로 지정하면 두 파일을 검증해 복사합니다. 마운트를 사용할 수 없는 경우 서버 관리 화면의 백업 결과를 확인하세요. `backup_interval_hours`와 `backup_check_seconds`로 생성 주기와 정기 검사 간격을, `*_keep`으로 보존 범위를 조정할 수 있습니다. 운영 서버에서의 수동 백업은 관리자 화면을 사용합니다. `bash phone_server.sh backup 경로.zip`은 서버를 중지한 상태의 점검·이전에 사용합니다. 기존 ZIP 형식은 브라우저에서 병합 복원합니다. 이력 스냅샷으로 기기 전체를 복구할 때는 새 데이터 폴더로 ZIP을 풀고, 같은 명칭의 SQLite 파일을 그 폴더의 `cloud.sqlite3`로 복사한 뒤 비밀번호를 새로 설정합니다. 현재 운영 데이터에 이력 스냅샷을 덮어쓰면 복사 시점 뒤의 변경이 사라질 수 있으므로 복제 폴더에서 확인하세요.

```sh
bash update_server.sh --check
bash update_server.sh --apply
```

갤럭시에서 초기 v0.4 전환은 검증한 브랜치의 **별도 코드 체크아웃**에서 진행합니다. 그 뒤 업데이트 도구의 기본 대상은 `main`이며 필요하면 구성의 `update_ref`를 검증된 브랜치로 설정하세요. 도구는 `git pull` 대신 원격 커밋을 별도 폴더에 풀고 의존성, 복제 데이터, 테스트로 확인합니다. 최근 2분에 동기화한 편집기가 있으면 적용을 중단합니다. 종료 후 기존 ZIP과 SQLite 스냅샷을 만들고 새 서버를 실행하며, HTTPS 상태 확인 실패 시 직전 코드와 DB로 복구합니다. 기본값은 수동 적용입니다. 자동 적용을 원할 때만 `update_mode`를 `automatic`으로 바꾸고 별도 Termux 작업에서 `bash update_server.sh --watch`를 실행합니다. `--watch`는 6시간 간격으로 같은 검사 경로를 실행합니다.

실제 갤럭시에서 첫 배포 전에 별도 포트·복제 데이터로 로그인, 인증서 신뢰, 두 기기 동기화, 중지·복구, 재부팅 후 자동 시작을 확인하세요.
