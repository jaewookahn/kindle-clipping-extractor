# 킨들 ↔ Calibre 무선 연결 (USB 없이) — 설계·검증·운영

작성일: 2026-12-14 · 대상: Kindle Colorsoft SE (FW 5.19.6, Véra 탈옥) · 상태: **운영 중** — 킨들 홈의 `calibre-connect` 문서를 열면 연결 (§9)

## 0. 한 줄 요약

Calibre에 기본으로 들어 있는 **"무선 기기 연결"(Smart Device App 프로토콜)**에 킨들이 클라이언트로 접속합니다.
Calibre 플러그인은 만들지 않습니다. 킨들 쪽에 표준 라이브러리만 쓰는 Python 클라이언트(`py3_slim`)를 두고,
킨들 홈의 문서 `calibre-connect`를 열 때 실행합니다(상시 데몬·주기 탐색 없음 — 사용자 결정).
킨들은 **나가는 연결만** 하므로 킨들에 수신 포트를 열지 않습니다.

```
[Mac: calibre 9.14]  ── "무선 기기 연결 시작" (TCP 리슨 + UDP 54982 등 5개 포트 응답)
        ▲  ① UDP 브로드캐스트 "hello" → 응답 "calibre wireless device client (on 호스트);<콘텐츠서버포트>,<무선포트>"
        │  ② TCP 접속 (킨들 → 맥)
        │  ③ 길이접두 JSON 메시지 "<len>[opcode, {...}]" 교환, 책 본문은 SEND_BOOK 직후 raw 바이트 스트림
[Kindle: /mnt/us/kingul/calibre/calibre_wireless.py  (py3_slim, stdlib only)]
        ├─ 목록: /var/local/cc.db 의 /mnt/us/documents 전체(사전 제외) + Calibre가 보낸 책
        ├─ 받은 책 → /mnt/us/documents/calibre/<이름>   (쓰기는 이 폴더만)
        └─ 삭제: 목록에 있는 책만, USB 킨들 드라이버와 같은 범위(.sdr·.apnx 등 포함)
```

## 1. 근거

| 사실 | 출처 |
|---|---|
| 킨들에서 Python 3.12(`py3_slim`)가 root로 동작, 부팅 시 `emergency.sh`가 데몬 기동 | `ON_DEVICE_AUTO_SYNC.md` §1·§2(2) |
| `lipc-wait-event`로 WiFi 연결·화면 해제 이벤트 수신 가능 | `tools/kindle_daemons/ksdk_sync_daemon.sh` |
| USB가 꽂혀 있으면 WiFi 패킷이 안 나감 (관찰 1건) | 메모리 `project_system_dir_fileserver`, `DATA_MODEL.md` §0.5 |
| 프로토콜: opcode 표, 핸드셰이크 필수 필드, 스트리밍 방식 | calibre `src/calibre/devices/smart_device_app/driver.py` (v9.14.0) |
| 클라이언트 구현 참고 | KOReader `plugins/calibre.koplugin/wireless.lua` |
| KFX Output 결과물은 단일(monolithic) `.kfx` — Calibre USB 드라이버도 그대로 복사만 함 | `KFX Output.zip`, `KFX Input.zip` (package_filetype: "KFX-ZIP → monolithic KFX") |

## 2. 프로토콜 요점 (클라이언트가 구현할 것)

- **발견**: UDP `255.255.255.255`의 `54982, 48123, 39001, 44044, 59678`로 아무 문자열이나 보내고 응답을 받습니다. 응답 정규식은 `calibre wireless device client \(on (.*)\);(\d*),(\d+)$`이고, 마지막 숫자가 접속할 TCP 포트입니다. 설정 파일에 `host:port`를 고정하면 이 단계를 건너뜁니다.
- **프레이밍**: `str(len(json)) + json`, json = `[opcode, {args}]`. 길이는 **바이트 수**입니다(KOReader `#json`, calibre `len(s)` 후 `as_bytes`). 한글 메타데이터가 들어가므로 UTF-8로 인코딩한 뒤 길이를 잽니다.
- **응답해야 하는 opcode**:

| opcode | 값 | 킨들 응답 |
|---|---|---|
| GET_INITIALIZATION_INFO | 9 | OK + `versionOK, maxBookContentPacketLen, acceptedExtensions, canStreamBooks, canStreamMetadata, canReceiveBookBinary, canDeleteMultipleBooks, canSendOkToSendbook, cacheUsesLpaths, canUseCachedMetadata, passwordHash, deviceKind, deviceName, appName, ccVersionNumber, coverHeight` |
| GET_DEVICE_INFORMATION | 3 | OK + `{device_info:{device_store_uuid, device_name}, version, device_version}` |
| SET_CALIBRE_DEVICE_INFO / SET_CALIBRE_DEVICE_NAME | 1 / 2 | 받은 driveinfo 저장 → OK |
| SET_LIBRARY_INFO | 19 | OK |
| FREE_SPACE / TOTAL_SPACE | 5 / 4 | `statvfs(/mnt/us)` 값 |
| GET_BOOK_COUNT | 6 | OK `{count, willStream, willScan}` → 책마다 OK `{priKey, uuid, lpath, last_modified, extension}`. 이어서 서버가 NOOP `{count}`·NOOP `{priKey}`로 전체 메타데이터를 요청하면 OK로 응답 |
| SEND_BOOK | 8 | lpath 검증 → OK `{lpath}` (`canSendOkToSendbook`) → 정확히 `length` 바이트를 raw로 수신·저장. 거부 시 ERROR `{message}` |
| SEND_BOOK_METADATA / SEND_BOOKLISTS | 16 / 7 | 응답 없음(서버가 기다리지 않음). 메타데이터만 갱신 |
| DELETE_BOOK | 13 | OK 1회 → lpath마다 OK `{uuid}` |
| GET_BOOK_FILE_SEGMENT | 14 | OK `{fileLength}` → raw 바이트 (Calibre로 가져오기) |
| NOOP | 12 | `ejecting` → OK 후 종료 / `count`·`priKey` → 위 메타데이터 흐름 / 그 외 → OK(keep-alive) |
| DISPLAY_MESSAGE | 17 | `messageKind == 1`이면 비밀번호 오류 → 로그 남기고 종료 |

- **비밀번호**: Calibre에 설정하면 `passwordHash = sha1(password + challenge)`.
  - 이 비밀번호는 **Calibre가 기기를 확인**하는 용도입니다. 반대 방향, 즉 킨들이 Calibre를 확인하는 장치는 프로토콜에 없습니다.
  - 그래서 킨들 쪽 보호는 세 가지로 합니다.
    1. 쓰기는 받는 폴더와 허용 확장자 안으로 가둡니다.
    2. 삭제는 목록에 있는 책만 됩니다(USB와 같은 범위). 사전과 목록에 없는 파일은 지우지 않습니다.
    3. `host=`로 연결할 맥을 고정합니다(실LAN에서 다른 응답자 192.168.1.142가 확인됨 → 필수 권장).
  - 클라이언트는 비밀번호가 없는 Calibre에는 접속하지 않습니다(`allow_no_password=1`로 해제). 실수로 열린 Calibre에 붙지 않게 하려는 것입니다.

## 3. 설계 결정 (최종)

| 항목 | 결정 | 이유 |
|---|---|---|
| 방식 | Calibre 기본 무선 기기 연결 + 킨들 쪽 클라이언트 (플러그인 없음) | Calibre 쪽 코드를 유지보수할 필요가 없다. 킨들은 나가는 연결만 한다 |
| 실행 시점 | **문서 `calibre-connect`를 열 때만** (2026-12-14 사용자 결정) | 부팅 상시 탐색(이벤트·주기)은 배터리·복잡도 대비 이득이 적다. 텔넷·Claude 없이 사용자 혼자 연결할 수 있다 |
| Calibre에 보여 줄 책 목록 | **USB와 같게: `documents/` 전체** (사용자 결정) | `cc.db`의 `Entry:Item`(사전 제외) + 보낸 책. 제목·저자는 `cc.db`에서 가져오고, Calibre가 보내거나 매칭한 책은 Calibre 메타데이터(uuid 포함)를 `books.json`에 보관한다 |
| 삭제 범위 | **USB 킨들 드라이버와 같게** (사용자 결정) | 책 파일 + `DELETE_EXTS`(`.sdr` 폴더, `.apnx`, `.mbp` 등) + 비게 된 하위 폴더. 사용자 판단: "실수로 지우는 건 유선·무선 마찬가지". 목록에 없는 파일(사전, 임의 파일)은 지우지 않는다 |
| 받는 폴더 | `/mnt/us/documents/calibre/` | Calibre가 정한 lpath 앞에 `calibre/`를 붙여 응답한다(`canSupportLpathChanges`). 쓰기는 이 폴더로 한정된다 |
| 연결할 맥 | `host=192.168.0.232,192.168.1.172` + `port=9090` | 무선만의 위험인 다른 맥의 접속을 막는다. 포트를 고정하면 UDP 탐색을 건너뛰고 바로 접속하므로 맥 VPN이 켜져 있어도 된다(§8) |
| 형식 우선순위 | `kfx, azw3, mobi, pdf, txt` | **KFX가 먼저다.** 무인 클리핑 파이프라인(`ksdk_extract_full.py`)이 `cc.db` ASIN → `.kfx` → `kfxlib`로 원문을 뽑기 때문에, azw3로 넣은 책은 하이라이트 원문이 비게 된다 |
| 상태·설정·로그 | `/mnt/us/kingul/calibre/{books.json, driveinfo.json, calibre_wireless.conf, calibre.log}` | `documents/` 밖에 둬서 라이브러리에 잡히지 않게 한다. `/mnt/us`는 FAT32라 `chmod 600`이 적용되지 않는다(비밀번호 파일은 누구나 읽기 가능 — 기존 `github_sync.conf`와 같은 조건) |
| 비활성화 | `/mnt/us/kingul/calibre/disabled` 또는 `/mnt/us/kingul/telnettrigger/disabled` | 기존 kill-switch(`emergency.sh` 삭제 → 전 데몬 중단)는 그대로 유지한다 |

## 4. 결정 기록 (2026-12-14)

| 질문 | 결정 | 비고 |
|---|---|---|
| 플러그인 vs 기본 무선 연결 vs WebDAV 마운트 | 기본 무선 연결(1안) | 킨들에 수신 포트가 없다 |
| 기존 장서 노출 | USB와 똑같이 전부 | 처음 설계는 "보낸 책만"이었으나 사용자가 변경 |
| 기존 장서 삭제 허용 | USB와 똑같이 | 무선만의 차이는 `host=`로 막는다 |
| 부팅 자동 실행 | 하지 않는다 → 문서 트리거 | "텔넷 암호가 없어서 불안함" 논의 중 결정. Calibre 클라이언트 자체는 수신 포트를 열지 않는다 |
| Calibre 포트 | 9090 고정 (사용자가 Calibre 설정에서 켬) | 고정 포트를 켤 때 포트 점유 오류가 났다 → §8 |

## 5. 검증

### 5.1 로컬 E2E — `test_against_calibre.py` (25/25)

맥의 calibre 9.14 `SMART_DEVICE_APP` 드라이버를 `calibre-debug -e`로 헤드리스 구동하고, 클라이언트를 맥 Python으로 붙였습니다.
- **격리:**
  - `CALIBRE_CONFIG_DIRECTORY`·`CALIBRE_CACHE_DIRECTORY`를 임시 폴더로 돌린다.
  - 모든 소켓은 127.0.0.1에만 바인드한다.
  - mDNS 공지는 막는다.
  - **UDP 탐색 포트는 시험 전용 포트로 교체한다**(`--broadcast-ports`). 같은 맥에서 사용자 Calibre GUI가 돌고 있어도 건드리지 않게 하기 위해서다.

| 범주 | 확인 항목 |
|---|---|
| 연결 | UDP 탐색 → TCP 접속 → 핸드셰이크 → 기기 정보·여유 공간. 첫 응답자가 TCP를 거부하면 다음 후보로 넘어간다. `host=` 핀은 다른 Calibre를 무시한다 |
| 목록 | 가짜 `cc.db`의 기존 장서가 나온다. 사전, 파일 없는 항목, root 밖 항목은 빠진다. 저자는 `j_credits`에서 온다. 한글 제목이 정상이다 |
| 보내기 | KFX 23 MB + 한글 txt. `calibre/` 접두로 저장되고 바이트가 동일하다. `../escape.kfx`·`evil.exe`는 ERROR로 거부한다 |
| 가져오기 | 기존(비-Calibre) 책도 Calibre로 가져오면 바이트가 동일하다 |
| 메타데이터 | 기존 책에 Calibre 메타데이터를 채택한다(uuid 유지). `books.json`에는 썸네일을 빼고 저장한다 |
| 삭제 | 기존 책 + `.sdr` + `.apnx`가 지워진다. 하위 폴더가 비면 정리하고 root는 유지한다. 목록 밖 파일(사전, 임의 파일)은 보호한다 |
| 인증 | 비밀번호가 틀리면 Calibre `OpenFailed`, 클라이언트 rc 3. 비밀번호 없는 Calibre는 클라이언트가 거부한다(rc 3) |
| 이전 | v1 `books.json`(받는 폴더 기준 lpath)을 v2(root 기준)로 이전한다 |

재실행: 스크립트 docstring 참조. 실행할 때마다 포트를 바꾼다. calibre가 `SO_REUSEADDR`를 쓰지 않아 같은 포트로 바로 재시작하면 bind가 실패하기 때문이다.

### 5.2 실기기 (Colorsoft, 2026-12-14)

| 항목 | 결과 |
|---|---|
| py3_slim 모듈 (socket·select·hashlib·json·struct·re·argparse) | 모두 있음 |
| 킨들 → Calibre 접속·핸드셰이크 | 성공. Calibre 9.14가 driveinfo를 기록했다 |
| KFX 전송 | 『우리동네 도서관』(22.5 MB), 『신의 전쟁』(7.8 MB) 수신 |
| 라이브러리 반영 | **자동** — `cc.db`에 즉시 등록되어 재스캔이 필요 없다(`com.lab126.scanner`에 `reScanFile`·`doFullScan`이 있으나 쓸 일이 없다) |
| 킨들에서 열기 | 사용자 확인: 정상 (monolithic KFX를 무선으로 보내도 USB와 같다) |
| v2 전체 목록 | **191권**(사전 5권 제외) → Calibre 자동 관리가 제목·저자로 매칭해 이후 150권에 메타데이터가 붙었다 |
| 문서 트리거 | `calibre-connect` 열기 18:43:52 → 18:43:54 접속, 194권 목록. 이후 텔넷을 닫아도 연결은 유지됐다 |
| 연결 지속 | 18:15 연결이 기기 잠자기를 지나 18:43까지 살아 있었다(소켓 유지) |

## 6. 위험·한계

- **같은 LAN의 다른 Calibre**: 프로토콜에 킨들이 Calibre를 확인하는 수단이 없다(§2). `host=`+`port=`로 이 맥에만 접속한다. 맥 IP가 바뀌면 접속이 안 되므로 공유기에서 맥 주소를 고정해 두기를 권장한다.
- **삭제는 USB와 같은 범위**: 무선이라고 더 막지 않는다(사용자 결정). KSDK 하이라이트는 `/mnt/us/system/ksdk/…` DB에 있어 책 파일·`.sdr` 삭제와 무관하다.
- **썸네일**: USB 킨들 드라이버는 삭제할 때 `system/thumbnails`의 표지 썸네일도 지우지만 이 클라이언트는 지우지 않는다(남아도 무해).
- **한글+ASIN 껍데기 `.sdr`**: 책을 열면 킨들이 만드는 `한글제목_ASIN.sdr` 껍데기는 이름이 달라 삭제 범위에 들지 않는다(USB와 같음).

## 7. 파일

| 파일 | 역할 |
|---|---|
| `tools/calibre_wireless/calibre_wireless.py` | 킨들 쪽 클라이언트 v2 (stdlib only, 맥에서도 동작 → 로컬 테스트 겸용) |
| `tools/calibre_wireless/test_against_calibre.py` | 맥 calibre 드라이버 헤드리스 E2E 테스트 25항목 (`calibre-debug -e`) |
| `tools/calibre_wireless/device_round.py` | 텔넷 경유 기기 작업: `check`(읽기) / `deploy` / `run` / `stop` / `status`. `deploy`는 비밀번호를 로컬 Calibre 설정에서 읽어 기기 설정에만 쓴다(출력하지 않음). `CW_PIN_HOSTS`, `CW_PORT` 환경변수 |
| `tools/calibre_wireless/calibre_wireless.conf.example` | 설정 예시 |
| `tools/calibre_wireless/calibre_wireless_daemon.sh` | **미사용** — 부팅 상시 탐색안(문서 트리거로 대체). 상시 실행으로 바꿀 때 참고 |
| `tools/kindle_daemons/telnet_trigger_daemon.sh` | 문서 열기 트리거(`calibre-connect.*` → 클라이언트 실행) — `ON_DEVICE_AUTO_SYNC.md` §5 |
| `tools/kindle_daemons/trigger_books/calibre-connect.mobi` | 표지가 있는 트리거 문서 (홈 제목 "Calibre 무선 연결") |

## 8. 실기기에서 겪은 문제와 원인

| 증상 | 원인 | 조치 |
|---|---|---|
| 킨들의 탐색에 **192.168.1.142(`cocoair`)가 응답**하는데 그 주소의 9090은 거부 | **맥 VPN(utun)이 켜져 있었다.** 홈 LAN 대역이 VPN으로 라우팅되어, 맥의 응답이 Synology NAS(VPN 서버, 192.168.1.142, MAC 제조사 Synology)를 거쳐 NAT됐다. 응답 문구의 호스트명은 맥(`cocoair`)이다 | `host=` 핀 + `port=9090`으로 탐색을 생략하고 0.232로 직접 접속한다. 킨들→맥(0.232) 방향 TCP는 VPN과 무관하게 성공했다 |
| v1이 첫 응답자에 접속 실패 후 조용히 종료 | 접속 예외를 로그에 남기지 않았다 | v2: 응답자를 모두 모아 차례로 시도하고, 실패를 로그에 남긴다 |
| Calibre "Failed to connect to port 9090" | "Use a fixed port"를 켜며 무선 서버가 재시작될 때, 이전 서버·연결이 9090을 아직 쥐고 있었다(calibre는 `SO_REUSEADDR`를 쓰지 않음) | 무선 연결을 멈추고 몇 초 뒤 다시 시작하거나 Calibre를 재시작한다 |
| 책 목록이 비어 있음(v1) | 설계상 "보낸 책만" 노출했다 | v2에서 전체 노출로 변경했다 |

## 9. 사용 절차 (2026-12-14 확정)

킨들 홈의 문서 **`calibre-connect`**를 열면 연결된다(문서 열기 트리거, `ON_DEVICE_AUTO_SYNC.md` §5). 텔넷이나 Claude가 필요 없다.

### 처음 한 번만

1. **Calibre(이 맥)**:
   - Connect/share → Start wireless device connection
   - 비밀번호를 설정한다(완료).
   - **"Use a fixed port" 9090을 켠다.** 기기 설정이 `port=9090`으로 바로 접속한다.
   - "Automatically start…"를 켜면 Calibre를 실행할 때 무선 서버도 함께 켜진다(선택).
2. 기기 설정 `/mnt/us/kingul/calibre/calibre_wireless.conf`: `password`, `host=192.168.0.232,192.168.1.172`, `port=9090` (배포 완료)
   - 포트를 고정했으므로 UDP 탐색을 건너뛴다. 따라서 맥 VPN이 켜져 있어도 연결된다(v1에서 VPN을 켠 상태로 0.232:9090 직접 접속 성공).
   - 맥 IP가 바뀌면 `host=`를 수정해야 한다. 공유기에서 맥 주소를 고정해 두기를 권장한다.

### 연결할 때마다

1. 맥에서 Calibre를 켠다(무선 서버가 켜져 있을 것).
2. 킨들 홈에서 **`calibre-connect`**를 연다 → 몇 초 안에 Calibre에 "Wireless device: Kindle Colorsoft"가 나타난다. 홈으로 나가도 연결은 유지된다.
3. USB와 똑같이 쓴다.
   - 보내기: Send to device → `documents/calibre/`, 킨들 홈에 자동으로 뜬다.
   - 목록: `documents/` 전체(사전 제외)
   - 삭제: USB와 같은 범위
   - 형식: KFX가 먼저다(클리핑 원문 추출이 KFX 기준).
4. 끝내기: Calibre에서 Eject를 누르거나 킨들을 잠자기로 보낸다.
   - 잠자기 뒤에도 소켓이 살아남는 경우가 있었다(18:15 연결이 18:43까지 유지).
   - 끊어진 경우에는 `calibre-connect`를 다시 열면 된다.

### 안 붙을 때

| 증상 | 확인 |
|---|---|
| 기기 아이콘이 안 생김 | Calibre 무선 서버가 켜져 있는지 · fixed port가 9090인지 · 맥 IP가 `host=`에 있는지 · 킨들 Wi-Fi |
| 이미 연결된 듯한데 안 보임 | 클라이언트가 하나만 돌게 돼 있다 → Calibre에서 Eject를 누른 뒤 `calibre-connect`를 다시 연다 |
| 비밀번호 오류 | Calibre 비밀번호를 바꿨다 → `telnet-15min`을 연 뒤 `device_round.py deploy`로 설정을 다시 배포한다 |

로그: 기기 `/mnt/us/kingul/calibre/calibre.log`, 트리거 `/mnt/us/kingul/telnettrigger/trigger.log`
