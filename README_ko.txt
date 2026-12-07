Linux/Chromebook: ~/MyEngineeringNote에서 .venv/bin/python server.py 실행(기존 SQLite 설정 및 포트 유지). Windows와 이전 JSON 모드는 --local. 자세한 내용 README_SERVER_ko.md.

인증 방식 변경: MyRoutine과 동일하게 고정 인증 키를 Authorization: Bearer 헤더로 API 요청에 사용합니다. 접속 주소 등록은 필요하지 않으며 기존 --public-origin 인자는 호환용으로만 무시됩니다. 기존 token.txt를 그대로 사용하고 업데이트 후 브라우저에서 한 번 다시 로그인하세요. 개인 브라우저의 localStorage에 인증 키를 저장하고, PDF/캡처 등 네이티브 파일 열기에는 읽기 전용 HttpOnly 쿠키를 사용합니다. 인증 해제 메뉴로 저장된 키와 쿠키를 지웁니다. 공용 인터넷에 HTTP 서버를 노출하지 마세요.

서버 안정성 및 복구 (원격 서버 변경 후)
- 변경된 상태만 순차적으로 비동기 저장하며 15초마다 서버 연결을 확인합니다. 연결이 복구되면 미저장 상태를 다시 전송합니다. 충돌 시 덮어쓰지 않습니다. 최초 화면을 열기만 해서는 저장하지 않지만 PDF 페이지/노트 선택 등 변경된 작업 상태는 저장합니다.
- 미저장 상태는 현재 브라우저의 localStorage에 임시 보존(용량 제한 있음). 사이드바 '서버 연결 / 필기 복구'에서 JSON 다운로드 및 현재 노트를 새 복구본으로 복사할 수 있습니다. 충돌 시 JSON을 먼저 저장하고 새로고침 후 복구하세요. JSON은 필기/연결 정보를 담고 원본 PDF/캡처 파일 자체는 포함하지 않습니다. 공용 기기에서 사용하지 말고 필요 시 임시 보존본을 삭제하세요.
- 서버 데이터 폴더 auto-backups/에 하루 1회 전체 ZIP 자동 백업, 최근 7개 유지. 복원 전에도 백업합니다. 서버가 꺼져 있으면 백업하지 않으며 저장 공간을 확인하세요. 다운로드 전송 중에는 전체 백업 잠금을 해제합니다. 인증 키는 포함하지 않습니다.
- 상단 저장 상태에 활성 브라우저 탭 수 및 최근 백업 시각이 표시됩니다(상태에 마우스를 올리면 확인). 동시 편집 병합은 지원하지 않습니다.

EngineeringNote 서버 접속 방식 (MyRoutine 호환 운영)

- Python 3.10 이상. Windows/크롬북 Linux 등에서 서버를 실행하고 다른 기기는 브라우저로 접속합니다. MyRoutine과는 별도 프로그램, 별도 데이터, 별도 인증 키이며 포트 8764를 유지합니다.
- Windows는 기존 Start_EngineeringNote.bat 사용. 최초 로그인에서 서버 콘솔에 표시되는 데이터 폴더의 token.txt (64자리)를 입력합니다. 키는 재시작해도 유지되며 ZIP 백업에는 포함하지 않습니다. 공유하지 마세요.
- 크롬북 Linux 터미널: 프로젝트 폴더에서 python3 -m venv .venv, source .venv/bin/activate, python -m pip install -r requirements.txt 실행. 이후 python server.py --host 127.0.0.1 --port 8764 --no-browser. MyRoutine 포트 8765는 그대로 유지합니다.
- Tailscale HTTPS Serve 사용 권장: 이미 운영 중인 MyRoutine Serve와 별도 HTTPS 포트(예: 8443)를 선택합니다. 서버를 python server.py --host 127.0.0.1 --port 8764 --no-browser 로 실행하고, 같은 크롬북에서 tailscale serve --bg --https=8443 http://127.0.0.1:8764 를 실행합니다. tailscale serve status로 기존 MyRoutine 매핑이 유지되는지 확인합니다. 브라우저에서 해당 HTTPS 주소 접속 후 인증 키 입력. Serve는 tailnet 전용이며 Funnel/공개 포트포워딩 금지. 실제 도메인/포트는 자신의 환경에 맞춰 입력하세요.
- Tailscale IPv4 직접 접속도 지원: python server.py --host <크롬북 Tailscale IPv4> --port 8764 --no-browser. 브라우저에서 http://<같은 IPv4>:8764. 직접 바인딩이 불가능한 환경만 --host 0.0.0.0 사용(신뢰할 수 있는 사설 네트워크 한정). HTTP 원격 접속은 브라우저 저장 위치 선택 대신 다운로드 방식으로 동작할 수 있습니다. HTTPS Serve 권장.
- 데이터는 기존 기본 경로(Windows %LOCALAPPDATA%/EngineeringNote-v0.1, Linux ~/EngineeringNote-v0.1) 및 --data 옵션 그대로 유지. 다른 서버로 옮길 때 기존 앱에서 전체 ZIP 백업을 내려받은 뒤 새 서버에서 전체 ZIP 복원. 기존 PC의 데이터가 자동 전송되지는 않습니다.
- 여러 기기에서 조회 가능하나 동시 편집 병합은 지원하지 않습니다. 다른 기기에서 상태를 저장했으면 오래된 페이지의 저장/복원을 거부합니다. 필기를 복사해 보관한 뒤 다시 연결하세요. 인증 해제는 사이드바 메뉴. Ctrl+Shift+S 강의 ZIP 내보내기 유지.

EngineeringNote v0.3.6 — 변경 사항은 업데이트 진행상황.txt 참고
이전 버전의 변경 사항은 V0.3.1_업데이트.txt 참고

강의자료 ZIP 내보내기: Ctrl+Shift+S에서 '강의자료 통합 ZIP (현재 노트)'를 선택하면 현재 노트의 HTML, LaTeX, 텍스트, 등록된 모든 원본/주석 PDF, 관련 캡처 및 강의 기록(JSONL/텍스트)을 하나의 ZIP으로 저장합니다. HTML의 이미지는 ZIP의 captures 폴더를 사용하므로 압축을 모두 풀고 note.html을 여세요. 다른 노트와 전체 notes.json은 포함하지 않습니다. 전체 백업 및 복원은 사이드바의 전체 ZIP 백업/복원 메뉴로만 이용하세요. 강의자료 ZIP은 복원용 백업이 아닙니다. 필기 자체의 PDF 인쇄는 기존 PDF / 인쇄 메뉴를 이용하세요.

EngineeringNote v0.2.3 — 첨자 입력 추가 수정본

실행: 기존 버전을 종료한 후 Start_EngineeringNote.bat. 포트 8764, 저장 경로 %LOCALAPPDATA%\EngineeringNote-v0.1 유지. 업데이트 전 통합 ZIP 백업을 권장합니다.

1. PDF 페이지 태그: 페이지를 넘긴 뒤 첫 일반 필기에서 언어에 관계없이 p.N을 자동 추가합니다. 한글 IME의 조합 시작 위치를 기억하고 확정 후 태그를 삽입합니다. 조합 중에는 커서나 편집 DOM을 강제로 변경하지 않습니다. 영어/숫자 입력 및 페이지 태그 체크박스의 기존 기능도 유지합니다.
2. 노트 폴더: 상단 ☰로 사이드바를 열고 + 폴더를 클릭합니다. 폴더 이름 옆 ＋는 해당 폴더에 새 노트 생성, ⋯는 이름 변경/삭제. 기존 노트는 미분류에 남습니다. 노트 옆 ↗ 또는 폴더 제목으로 드래그하여 이동합니다. 폴더 제목 클릭으로 펼치거나 접습니다. 폴더를 삭제해도 내부 노트는 삭제하지 않고 미분류로 이동합니다. 폴더는 한 단계(하위 폴더 없음)입니다.
3. 폴더 정보는 기존 notes.json에 함께 저장합니다. PDF 원본, 주석, 캡처, 강의 로그는 이동하지 않고 기존 노트 ID를 유지합니다. 통합 ZIP 백업에 자동 포함됩니다. JSON 노트 가져오기에서도 폴더 이름을 매핑합니다(기존 JSON 가져오기 범위는 동일).

4. 첨자 확정: Space는 변환에만 사용하며 실제 공백은 넣지 않습니다. 공백이 필요하면 Space를 한 번 더 누릅니다. 2^n+1, x_i-1, a_1^n+1처럼 공백 없는 연산식도 지원합니다. Ctrl+Z는 변환 전 원문과 확정용 공백을 복원합니다. 중괄호로 감싸면 내부 공백도 사용할 수 있습니다.

테스트: 첨자 확정, 공백 미삽입, 복합 첨자, 실행 취소/재실행, 중첩 제곱, 중간 위치 편집도 Chromium에서 확인했습니다. Chromium CDP 한글 조합, 마지막 음절만 전달되는 모의 조합 이벤트, 영문/숫자, 마우스 페이지 이동 후 재클릭 없는 입력, 조합 취소, 태그 끄기, 폴더 생성/이동/드래그/새 노트/재로딩/이름 변경/삭제 후 노트 보존을 모의 API 환경에서 검증했습니다. 실제 Windows IME/Chrome/Edge 및 전체 회귀 테스트는 미검증입니다.

--- 이전 버전 사용 설명 ---
EngineeringNote v0.2.2 — 이전 변경사항

기존 앱을 종료하고 Start_EngineeringNote.bat 실행. 기본 포트 8764, 기존 저장 경로 %LOCALAPPDATA%\EngineeringNote-v0.1 유지. 업데이트 전 통합 ZIP 백업 권장.

1. PDF 페이지 전환 직후 한글 조합 도중 페이지 태그를 삽입하지 않도록 변경. 조합 확정 후 자동 태그를 붙입니다. 별도의 공백 입력은 필요하지 않습니다. 이전/다음 페이지 버튼은 필기창의 포커스를 유지합니다.
2. abc/;; → abc가 분자로 이동하고 커서는 빈 분모로 이동. 공백 직후부터 현재 위치까지의 연속된 식을 대상으로 하며, 이미 작성한 수식과 기호도 구조를 유지합니다. Ctrl+Z로 변환 직전 문자 복원. 분모 입력 후 Tab으로 수식 밖 이동.
3. Ctrl+V로 클립보드의 이미지 파일을 일반 필기 영역에 삽입. Windows 캡처 도구(Win+Shift+S) 등에서 복사한 이미지를 지원합니다. 한 장 20MB/4천만 픽셀 제한. PNG로 디스크 captures 폴더에 저장하며 동일 PNG 데이터는 중복 저장하지 않습니다. HTML 내보내기 및 ZIP 백업에 포함. TeX 내보내기는 이미지 파일 식별자만 텍스트로 표시하며 이미지 자체는 포함하지 않습니다. 수식 슬롯 내 사진은 지원하지 않습니다. 사진 삭제 후에도 실행 취소 및 백업을 위해 파일은 유지됩니다.
4. v0.2.1 내부 설명 단축키 Ctrl+Alt+E 유지.

테스트: Chromium 모의 API에서 조합 이벤트, 첨자/기호를 포함한 분수, 클립보드 이미지 입력/실행 취소/재실행/노트 다시 읽기를 확인. 실제 로컬 서버에 PNG/JPEG 업로드, 읽기, 동일 데이터 중복 제거 및 백업 포함 확인. Windows 자체 IME 및 시스템 클립보드는 별도 확인 필요.

--- 이전 버전 사용 설명 ---
EngineeringNote v0.2.1 — 업데이트 및 테스트 안내

[설치 / 데이터 보존]
1. 실행 중인 이전 버전 콘솔을 종료하기 전에 통합 ZIP 백업을 저장합니다.
2. v0.2.1 ZIP을 새 폴더에 풉니다. Start_EngineeringNote.bat를 실행합니다.
3. http://127.0.0.1:8764/ (포트 8764 기본값).
4. 기존 저장 경로 %LOCALAPPDATA%\EngineeringNote-v0.1 을 그대로 사용합니다.
   기존 사용자 정의 --data 경로가 있었다면 같은 경로를 지정하세요.
   두 버전을 동시에 실행하여 동일한 데이터 폴더에 쓰지 마세요.
   v0.2.1은 데이터 복사/삭제 없이 기존 노트를 읽습니다. 백업은 필수 권장.
   처음 실행하면 Python 가상환경과 PDF 라이브러리 설치가 필요할 수 있습니다.

[v0.2.1 새 기능]
- x, a, 그리스 문자 등의 단순 밑 문자와 아래첨자 사이 여백 축소. 괄호 및 복합 밑 문자의 간격은 그대로 유지.
- 필기 내부 설명: 일반 문자 또는 한 줄의 수식을 선택 -> 플로팅 툴바의 '↗ 설명' 버튼 또는 Ctrl+Alt+E.
  설명 단축키는 PDF · 서식 단축키 설정에서 변경할 수 있습니다.
  원문에는 N1 등의 번호와 점선 표시, 노트 맨 끝에는 '설명 N1'과 입력 커서가 생성됩니다.
  설명 번호 클릭 = 원문 이동, 원문 Ctrl+클릭 = 첫 연결 설명 이동.
  이미 연결된 원문 안의 일부를 선택하면 같은 원문에 추가 설명을 연결할 수 있습니다.
  설명 참조를 모두 삭제하면 원문 내용은 남고 표시만 제거됩니다. 원문을 지워도 작성한 설명은 보존되며 연결 끊김을 표시합니다.
  Ctrl+Z/Y, 같은 노트 내 설명 참조 복붙, HTML 저장 및 ZIP 백업 지원.
  LaTeX 내보내기는 원문과 설명 번호를 유지하지만 연결 자체를 재생성하지는 않습니다.
  강의 중 새 설명 연결은 별도 internal_reference 이벤트와 기존 필기 변경 로그에 기록됩니다.
  여러 문단을 가로지르는 선택은 지원하지 않습니다.

[기존 v0.2 기능]
- 새 노트 제목: YYMMDD 요 HH:MM (예: 261124 화 15:23, PC 현지시각). 기존 제목은 변경하지 않습니다.
- 강의 타이머 옆에 시작 HH:MM:SS 표시. 종료 후 마지막 시작 시각 유지.
- a_1 입력 중엔 원문 유지. Space 입력 시 편집 가능한 첨자로 변환 (v0.2.3 수정본부터 공백 미삽입).
- Ctrl+Z: 첨자 변환 직전 원문(공백 포함). Ctrl+Y / Ctrl+Shift+Z: 재적용.
- (x+y)_i , a_1^2 , a^2_1 등 지원. a_1 Space 이후 ^2 Space는 (a₁)².
- 첨자 값은 문자/숫자, 공백 없는 기본 연산식 또는 중괄호로 감싼 내용. 예: x_{i+1} Space.
- tau;; 와 같은 등록된 명령어는 슬래시 명령어와 같은 구조로 확정.
  존재하지 않는 명령어는 원문 그대로. /ddot은 편집 가능한 수식.
- PDF 참조를 복사/붙여넣기하면 같은 노트의 같은 원본 주석을 참조합니다.
- F2로 영역 참조를 만든 뒤 F2를 빠르게 두 번 누르면(650ms 이내)
  마지막 주석의 참조를 현재 필기 커서에 하나 더 삽입합니다.
- 마지막 연결 참조 삭제 시 PDF 쪽 주석도 삭제. Ctrl+Z로 함께 복원.
  PDF 쪽 주석 삭제 도구는 해당 연결 참조도 제거. Ctrl+Z로 함께 복원.
  연결하지 않은 독립 PDF 주석은 참조 삭제의 대상이 아닙니다.
- 선택 영역 위/아래에 2줄 플로팅 서식 툴바. 한 줄의 문자·수식에 공학 서식 적용.
- 일반 서식: Ctrl+B, Ctrl+I, Ctrl+U, Ctrl+Shift+X, Ctrl+\, 글자색, 형광펜색.
- 공학 서식: Alt+. dot, Alt+Shift+. ddot, Alt+V vector, Alt+Shift+V boldvector,
  Alt+H hat, Alt+- bar, Alt+T tilde.
- 공학 서식은 선택 상태에만 적용. 동일 서식 재선택 시 제거, dot/ddot 서로 대체.
  벡터/윗점 등 중첩 지원. / 감싸기 기능 유지, /ddot 및 /boldvector 추가.
- PDF · 서식 단축키 설정: PDF와 서식 단축키 간 중복, 기존 편집/브라우저의
  알려진 기본 단축키 검사. Ctrl+U 등은 필기 영역에서만 가로챕니다.
  Windows/Chrome/Edge가 먼저 가로채는 조합은 설정에서 변경하세요.
- 강의 로그에 HTML 변경분도 기록. 텍스트/LaTeX 변경분과 시간·PDF 페이지 유지.
- LaTeX 내보내기: xcolor 및 ulem 패키지 포함. 일반 색·밑줄·취소선 표현.
  LaTeX 가져오기에서 임의 문서 서식 전체의 완전한 왕복 보존은 보장하지 않습니다.
  원본 구조와 색·서식 보존에는 ZIP 백업과 HTML 내보내기를 권장합니다.

[검증 범위]
Chromium 헤드리스에서 API를 모의 응답으로 대체하여 실제 키 입력 및 DOM 테스트:
첨자/공백/undo/redo/괄호/중첩, tau;;, 벡터/윗점/ddot 중첩/토글,
일반 굵기/밑줄/취소선, LaTeX ddot 가져오기, 시작 시각, PDF 주석 생성,
F2 연타, 동일 참조 복붙, 마지막 참조 삭제/undo/redo 확인.
실제 Windows Chrome/Edge 및 한글 IME, 실제 PDF 로컬 HTTP 연결은 사용자 검증 필요.
기존 기능의 전체 회귀 테스트는 아직 하지 못했습니다. 테스트용 Sample_Lecture.pdf 포함.

v0.1의 전체 기능은 README_v0.1_ko.txt 참조(구 포트 8765 설명은 8764로 읽으세요).

크롬북 Linux에서 선택적 자동 시작: 실제 프로젝트/데이터 경로 및 Tailscale 설정에 맞춰 아래 내용을 ~/.config/systemd/user/engineeringnote.service 에 저장하세요. 사용자 systemd가 지원되는 환경에서만 사용하세요. 기존 수동 서버를 먼저 종료합니다.

[Unit]
Description=EngineeringNote server
After=network-online.target

[Service]
WorkingDirectory=%h/MyEngineeringNote
ExecStart=%h/MyEngineeringNote/.venv/bin/python %h/MyEngineeringNote/server.py --host 127.0.0.1 --port 8764 --no-browser
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target

systemctl --user daemon-reload
systemctl --user enable --now engineeringnote.service
systemctl --user status engineeringnote.service
journalctl --user -u engineeringnote.service -f

크롬북 Linux 컨테이너 자체가 종료/절전되면 서버도 정지할 수 있습니다. 이 문서의 설정은 자동 적용되지 않습니다.
