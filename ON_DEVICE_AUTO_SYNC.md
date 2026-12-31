# 온디바이스 한글 자판 안정화 & 무인 클리핑 자동 동기화 (Kindle 5.19.6)

작성일: 2026-12-02 · 갱신: 2026-12-14 (표지 조명·문서 트리거·Calibre 무선 연결, §5)  
대상 기기: Kindle Colorsoft SE (FW 5.19.6, Véra 탈옥)

## 1. 전체 구조 (케이블·맥 불필요)

```
[Kindle Colorsoft 5.19.6]
  ├─ /etc/upstart/kmc.conf (Véra 기본 등록) → 매 부팅(framework_ready)마다 /mnt/us/emergency.sh 실행
  ├─ /mnt/us/kingul/kingul_daemon.sh
  │    └─ keyboard.conf(Korean) 자동 복구 + kingul(0.5초 패치) 1초 자동 부활(respawn)
  ├─ /mnt/us/kingul/cover_light_daemon.sh        (2026-12-14, §5)
  │    └─ 대기 화면(표지) 진입 시 평소 조명 값으로 60초 켬 → 끄고 잠듦
  ├─ /mnt/us/kingul/telnet_trigger_daemon.sh     (2026-12-14, §5)
  │    ├─ 문서 telnet-15min 열기   → telnetd(2323) 15분 개방 후 자동 닫힘
  │    └─ 문서 calibre-connect 열기 → /mnt/us/kingul/calibre/calibre_wireless.py (Calibre 무선 연결)
  └─ /mnt/us/kingul/ksdk_sync_daemon.sh
       ├─ lipc-wait-event (WiFi 연결 / 화면 잠금·해제 / 30분 주기)
       ├─ /mnt/us/kingul/py3_slim (포터블 ARMv7 Python 3.12.16 + kfxlib, 11MB)
       ├─ /var/local/cc.db (5ms 만에 ASIN → .kfx 경로 조회)
       ├─ /mnt/us/kingul/ksdk_extract_full.py (책당 1회만 파싱 → text_cache/<ASIN>.json.gz)
       └─ /mnt/us/kingul/ksdk_sync_github.sh (SHA-256 변경 시만 GitHub Contents API PUT)
               │
               ▼  clippings_full.tsv (~1.3MB, 원문·제목·저자·페이지·KL·챕터·색상·메모 포함)
[Private GitHub: jaewookahn/kindle-clippings-backup]
  └─ .github/workflows/sync-notion.yml (push 감지 자동 실행)
       └─ sync/sync_tsv_to_notion.py (skip_existing=True → 신규 클리핑만 생성 + 바뀐 책만 렌더링)
               │
               ▼
[Notion 통합 Books DB + Clippings DB]
```

---

## 2. 해결한 문제 3가지

### (1) 한글 자판 자모 풀림 & 앞글자 꼬임
- **자모 풀림 원인**: `kingul` 바이너리에 X11 `XSetErrorHandler`가 없어 팝업/검색창이 닫힐 때(`BadWindow`) 프로세스가 종료되며, 자동 재시작이 없어 이후 입력이 자모로 분리됨. `/var/local/system/keyboard.conf`에서 `Korean` 항목도 주기적으로 초기화됨.
- **앞글자 꼬임 원인**: `kingul` 유휴 폴링 주기가 `3,000,000us`(3초)로 하드코딩돼 있어, 입력창을 연 직후 1~3초 안에 친 첫 1~2타를 놓침.
- **조치**:
  - `kingul`의 유휴 슬립을 `500,000us`(0.5초)로 패치(화면 잠금 시 10초 슬립은 유지, 원본은 `/mnt/us/kingul/bin/kingul.orig` 보관).
  - `tools/kindle_daemons/kingul_daemon.sh` 감시 루프로 `keyboard.conf` 자동 복구 + `kingul` 종료 시 1초 내 자동 재시작.

### (2) `;log mrpi` 수동 입력 제거 (부팅 자동 기동)
- Véra 탈옥이 설치한 `/etc/upstart/kmc.conf`가 매 부팅(`framework_ready`) 시 `/mnt/us/emergency.sh`를 `root`로 자동 실행함을 확인.
- 읽기 전용 `/` 파티션을 전혀 수정하지 않고 `tools/kindle_daemons/emergency.sh`를 `/mnt/us/emergency.sh`에 배치해 `kingul_daemon.sh`와 `ksdk_sync_daemon.sh`를 백그라운드 자동 기동.
- 평상시 `telnetd`(2323 포트)는 닫아 둔다.
- 필요할 때는 킨들 홈의 문서 **`telnet-15min`을 열면 15분간 개방**된다(2026-12-14~, §5).
- `;log mrpi`도 여전히 동작한다.

### (3) 킨들 온디바이스 원문 추출 → Private GitHub → GitHub Actions → Notion
- **포터블 런타임**: `astral-sh/python-build-standalone`의 `cpython-3.12.16-armv7-unknown-linux-gnueabihf-install_only_stripped`에서 불필요 모듈·심볼릭 링크(FAT32 호환)를 제거하고 Calibre `KFX Input`의 순수 Python `kfxlib`를 포함해 11MB 번들(`py3_slim`) 구성. 최대 glibc 요구 2.17, `libz.so.1` 비의존.
- **`kfxlib` 무의존 실행**: 이미지/PDF/XML 출력용 의존성(`PIL`, `lxml`, `pypdf`, `cryptography`)을 `sys.meta_path` 스텁으로 처리해 표준 라이브러리만으로 텍스트·페이지맵·KL·목차 추출.
- **5ms 책 파일 매칭**: `/var/local/cc.db`의 `Entries(p_cdeKey, p_location, p_titles_0_nominal, j_credits)`로 165권 전체에서 디렉터리 스캔 없이 즉시 `.kfx` 경로 조회.
- **실측 결과 (2026-12-02)**:
  - 킨들 내 36 / 36권 100% 매칭 (`drm=0`, `unmatched=0`), 3,992건 중 하이라이트·메모 3,223건 본문 추출 완료 (`clippings_full.tsv` 1.30 MB, 기기 내 36권 캐시 11.6 MB).
  - 킨들 5.19.6의 `awk` 세그폴트(`rc=139`) 회피를 위해 `ksdk_sync_github.sh`에서 `cut` 사용.
  - GitHub Actions 최초 백필(`Run #46817022756`): 신규 1,942건 생성 / 기존 2,050건 스킵 / 키 없음 0 / 오류 0. (`벨킨 이야기, 스페이드 여왕` 구 빈 저자 키 자동 정렬로 중복 0건 유지.)

---

## 3. 스크립트 목록

| 파일 | 역할 |
|---|---|
| `tools/kindle_daemons/emergency.sh` | `/mnt/us/emergency.sh` 부팅 진입점 (`kmc.conf` 호출) |
| `tools/kindle_daemons/kingul_daemon.sh` | `kingul` 자동 부활(1초) + `keyboard.conf` 자동 복구 |
| `tools/kindle_daemons/ksdk_extract_full.py` | 킨들 온디바이스 KSDK + `cc.db` + `kfxlib` 원문 TSV 생성 |
| `tools/kindle_daemons/ksdk_sync_github.sh` | SHA-256 변경 감지 + GitHub Contents API HTTPS PUT |
| `tools/kindle_daemons/ksdk_sync_daemon.sh` | `lipc-wait-event` 기반 백그라운드 이벤트 감시 데몬 |
| `tools/kindle_daemons/github_sync.conf.example` | 기기 설정 예시 (`/mnt/us/kingul/github_sync.conf`, `chmod 600`) |
| `tools/kindle_daemons/cover_light_daemon.sh` | 대기 화면(표지) 프런트라이트 1분 유지 (§5) |
| `tools/kindle_daemons/telnet_trigger_daemon.sh` | 문서 열기 트리거: 텔넷 15분 / Calibre 연결 (§5) |
| `tools/kindle_daemons/make_trigger_books.py` → `trigger_books/` | 트리거 문서 2종(MOBI, 컬러 표지)과 홈 썸네일 생성 (§5) |
| `tools/kindle_daemons/telnet-15min.txt`·`calibre-connect.txt` | 트리거 문서 본문(원본). 기기에는 MOBI로 배치 |
| `tools/calibre_wireless/` | Calibre 무선 클라이언트·테스트·기기 작업 스크립트 — `CALIBRE_WIRELESS_PLAN.md` |
| `tools/kindle_daemons/deploy.py` | 텔넷 경유 일괄 배포 및 SHA-256 검증 스크립트 |
| `tools/sync_full_tsv_to_notion.py` | `clippings_full.tsv` → Notion Clippings/Books DB 증분 동기화 (`skip_existing=True`) |

---

## 4. 운영·트러블슈팅

- **인증 토큰**: 기기 `/mnt/us/kingul/github_sync.conf`에는 `jaewookahn/kindle-clippings-backup` 1개 레포의 `Contents: Read and write` 권한만 부여한 Fine-grained PAT 저장 (로컬 저장소 미포함).
- **GitHub Actions Secrets**: `NOTION_TOKEN`, `NOTION_CLIPPINGS_DB`, `NOTION_BOOKS_DB` 등록 완료.
- **수동 강제 동기화**: GitHub Actions 탭에서 `Sync Kindle Clippings to Notion` → `Run workflow` (`dry_run` 선택 가능).
- **긴급 비활성화**: USB 연결 또는 텔넷에서 `/mnt/us/emergency.sh`를 삭제하고 재부팅하면 모든 사용자 데몬이 중단됨 (루트 파티션 무수정).
- **개별 비활성화(2026-12-14~)**:
  - 표지 조명: `/mnt/us/kingul/coverlight/disabled`
  - 문서 트리거(텔넷·Calibre 둘 다): `/mnt/us/kingul/telnettrigger/disabled`
  - Calibre 클라이언트만: `/mnt/us/kingul/calibre/disabled`
- **텔넷 운영 원칙(2026-12-14 사용자 결정)**: 필요할 때만 연다(문서 `telnet-15min`). 작업이 끝나면 닫는다(`date +%s > /var/run/telnet_trigger.deadline`).
  - 자동 업로드·표지 조명·Calibre 연결은 텔넷과 무관하다. 재부팅으로 텔넷이 닫혀 있던 2.4일 동안에도 업로드는 계속됐다.
- **추가 로그**:
  - 표지 조명: `/mnt/us/kingul/coverlight/coverlight.log`
  - 문서 트리거: `/mnt/us/kingul/telnettrigger/trigger.log`
  - Calibre: `/mnt/us/kingul/calibre/calibre.log`
- **로그 위치 (기기 내)**:
  - 한글 데몬: `/mnt/us/kingul/daemon.log`
  - GitHub 업로더: `/mnt/us/kingul/sync.log`

---

## 5. 추가 데몬 (2026-12-14)

`emergency.sh`가 부팅 때 띄우는 데몬은 이제 **4개**입니다: kingul, KSDK 업로드, 표지 조명, 텔넷 트리거.

### 대기 화면 표지 조명 — `cover_light_daemon.sh`

- **문제:** Colorsoft는 대기 화면에 컬러 표지를 띄우지만 조명을 꺼서 잘 안 보인다.
- **동작:**
  - `goingToScreenSaver`가 오면 2초 뒤 조명을 평소 값으로 켜고 60초 동안 유지한다.
  - 평소 값은 `fp9967-bl0`(흰색)과 `bl1`(노란색)이며, 화면을 켤 때마다 기억해 둔다.
  - 60초가 지나면 끄고 평소처럼 잠든다.
- **실측 (배터리 상태):**
  - 18:21:17 진입 → 18:21:19 켬 → 18:22:19 끔(`readyToSuspend`) → 18:22:37 잠듦.
  - `deferSuspend`의 효과는 확인하지 못했다. 1분과 기기 기본 시간이 겹쳤기 때문이다. 1분보다 길게 바꿀 때 재확인이 필요하다.
- **설정:**
  - 끄기: `/mnt/us/kingul/coverlight/disabled`
  - 시간 변경: `/mnt/us/kingul/coverlight/hold_seconds`
- **함정:** `lipc-wait-event`는 소스를 인자로 줘야 한다(`lipc-wait-event com.lab126.powerd ev1,ev2`). stdin으로 넘기려면 `-l`이 필요하다. 처음 배포본은 이걸 빠뜨려 이벤트를 받지 못했다.

### 문서 열기 트리거 — `telnet_trigger_daemon.sh` (텔넷 15분 / Calibre 연결)

- **신호:** 책을 열면 `com.lab126.appmgrd`의 `historyChange` 이벤트에 `file:///mnt/us/documents/…` 경로가 실린다(실측).
- **동작:**
  - 문서 `telnet-15min.*`(기기에는 `telnet-15min.mobi`, 홈 제목 "텔넷 켜기 (15분)")를 열면 `busybox telnetd -F -b <wlan0 IP>:2323 -l /bin/sh`를 띄운다.
  - 파일 이름 앞부분으로 판정하므로 확장자는 무관하다.
  - 15분 뒤 자동으로 닫는다. 다시 열면 15분 연장된다.
  - 이미 2323이 열려 있으면 새로 띄우지 않는다.
- **실측:** 18:38:10 열림. 마감 시각을 앞당기니 약 12초 뒤 닫힘.
- **`calibre-connect.txt`를 열면** Calibre 무선 클라이언트를 실행한다.
  - 실측: 18:43:52 실행, 18:43:54 접속, 194권 목록. 이후 텔넷을 닫아도 연결은 유지됐다.
- **설정:**
  - 끄기: `/mnt/us/kingul/telnettrigger/disabled` (두 트리거 모두)
  - 텔넷 즉시 닫기: `date +%s > /var/run/telnet_trigger.deadline`
  - 상태 파일(pid·마감)은 `/var/run`(tmpfs)에 둔다. 재부팅하면 비워져 PID 재사용 오살을 막는다.
- **배경:**
  - 텔넷은 인증 없는 루트 셸이라 사용자가 "필요할 때만" 쓰기로 결정했다.
  - MAC 기준 방화벽은 맥의 유선 경로가 공유기를 경유해 실패했고, 자동 해제 장치로 복구했다.
- **함정:** 텔넷 세션에서 `( sleep; kill ) &`로 띄운 작업은 세션이 끝날 때 SIGHUP으로 함께 죽는다. `nohup sh -c '…' &`로 띄워야 한다.

### 트리거 문서 표지 — `make_trigger_books.py`

- `.txt`에는 표지가 없다. 그래서 Pillow로 컬러 표지(1264×1680)를 그리고 `ebook-convert`로 **MOBI**를 만든다.
  - 홈 제목은 "텔넷 켜기 (15분)", "Calibre 무선 연결"이다.
  - 텔넷 표지는 사용자 요청으로 밝은 녹색 바탕이다. 어두운 바탕은 Colorsoft에서 잘 안 보였다.
- **함정: 사이드로드 MOBI가 `EBOK`(구매 책)로 등록되어 홈에 표지가 안 뜬다.**
  - `--personal-doc`은 변환 옵션이 아니라 USB 전송 시 태그다. 그래서 파일은 EBOK로 남는다.
  - 킨들은 EBOK 표지를 파일 안이 아니라 썸네일 캐시에서 찾는다.
  - 해결: Calibre USB 드라이버와 같은 방식으로 `/mnt/us/system/thumbnails/thumbnail_<cdeKey>_EBOK_portrait.jpg`를 직접 넣는다(높이 600). `cdeKey`는 `cc.db`의 `p_cdeKey`이며, MOBI EXTH의 ASIN(Calibre uuid)과 같다.
- **표지를 바꿀 때**:
  - `ebook-convert`로 다시 만들면 ASIN(uuid)이 새로 생겨 썸네일 이름이 어긋난다.
  - `ebook-meta 파일.mobi --cover 새표지.jpg`로 **제자리에서 교체**하면 ASIN이 유지된다. 그다음 같은 이름의 썸네일만 덮어쓴다.
  - 기기 현재 키: telnet `fbab550c-…`, calibre `049e1c7f-…` (`trigger_books/thumbnail_*.jpg`)

### 텔넷 방화벽 시도(기각, 2026-12-14)

- **시도한 것:** "열어 두되 이 맥만"을 위해 `iptables -m mac --mac-source`로 맥의 Wi-Fi·유선 MAC만 2323 허용
- **결과:** 실패했다. VPN을 끈 뒤 맥이 유선(en9) 경로로 킨들에 접속했는데, 그 경로가 공유기(192.168.1.1)를 경유해 킨들에는 발신 MAC이 공유기 것으로 보였다.
  - VPN을 켜면 킨들에는 Synology NAS(192.168.1.142)로 보인다.
- **복구:** 규칙을 넣을 때 **2분 자동 해제 타이머**를 함께 걸어 둔 덕에 97초 만에 복구했다. 시험 규칙은 모두 삭제했다(INPUT 체인 비어 있음).
- **결론:** 방화벽 대신 "필요할 때만 열기"(문서 트리거 + 15분 제한)로 정했다.

### `;log mrpi`가 홈에 `ksdk_export_done` 문서를 만들던 문제 (2026-12-14 해결)

- **원인:** `;log mrpi` 처리 스크립트(`/mnt/us/extensions/MRInstaller/bin/mrinstaller.sh` = `tools/mrinstaller_wifi_server.sh`)가 끝에서 `/mnt/us/documents/ksdk_export_done.txt`를 만들었다.
  - MTP 시절에 완료 신호로 쓰던 파일인데, 지금은 읽는 도구가 없다.
  - `documents/` 안의 `.txt`라 킨들 홈에 문서로 떴다.
- **조치:** 그 줄을 지우고 완료 기록은 `ksdk_export/probe_extract.log`(`.log`는 홈에 안 뜸)에 남긴다. 같은 마커를 만들던 대안 스크립트 `tools/ksdk_push.sh`도 같이 고쳤다.
- **기기 배치본과 저장소의 차이:** 기기 배치본에만 있던 "kingul이 꺼져 있으면 켜기" 블록을 저장소에 합쳤다. 교체 전에 해시를 비교했고(기기 `53bbfc66…` ≠ 저장소 `cb9a1dd8…`), 차이를 확인한 뒤 진행했다. 현재 기기와 저장소는 주석을 빼면 동일하다.

### 홈 화면 스토어 추천 줄 비우기 (2026-12-30, 1단계 시험 — 진행 중)

- **배경:** 이 기기는 광고 기기가 아니다(`com.lab126.adManager` `isAdUnitDevice=0`, `/var/local/adunits` 없음). 홈에 보이던 것은 아마존 **스토어 추천** 줄이다. 5.13.7 이후 새 홈에는 이걸 끄는 공식 스위치가 없다(설정 → Home and Library에는 "Library tab", "Reading options"뿐).
- **헛짚은 것:** `adManager`의 `recommendedAdsPref`를 0으로 바꿔 재시작했지만 효과가 없었다. 원래 값 1로 되돌렸다.
- **구조:**
  - 홈의 추천 줄은 서버가 보낸 "캠페인" 13개다(`/var/local/cmm/home/<uuid>`, KU 가입 유도·개인화 추천·베스트셀러·Goodreads 등).
  - 표시 순서는 `/var/local/cmm/home/group.json`의 `unpinned` 목록이 정한다.
  - 원본 응답은 `home_response.json.gz`, 표지 이미지는 `/mnt/us/system/cmm/home/*.jpg`에 있다.
  - 내 책 줄은 이 캐시와 무관하다.
- **조치(1단계):** `cmm` 백업 후 `group.json`을 `{"pinned":{},"unpinned":[]}`로 비웠다.
  - 백업: 기기 `/mnt/us/kingul/cmm_backup_20261230-101120.tar`, 맥 `~/kindle_annotation_backup/cmm-20261230-101119/`
  - 홈이 다시 그려지자 스토어 추천 13줄이 사라졌다. `initctl restart kppmainapp` 뒤에도 비운 목록이 유지됐다.
- **남은 것:**
  - "Read your way", "Did you know", "Find your next great read" 세 장은 남았다. 문구가 `cmm` 캐시나 홈 앱 코드·언어 파일에 없다 → 이미지 배너이거나 다른 경로로 추정된다(미확인).
  - 서버가 나중에 `group.json`을 다시 채우는지 지켜본 뒤 2단계(파일 잠금 또는 다시 비우는 데몬)를 판단한다.
- **되돌리기:** `tar -C /var/local -xf /mnt/us/kingul/cmm_backup_20261230-101120.tar` 후 `initctl restart kppmainapp`

---

## 6. Kindle Scribe (1세대, FW 5.19.6) — 탈옥과 배포 (2026-12-30)

**기기**: Kindle Scribe 1세대, USB `idProduct` 39297(0x9981), Wi-Fi IP 192.168.0.38(DHCP)

**하이라이트 회수 먼저 (탈옥 불필요)**
- Scribe는 MTP로 `system/`까지 노출한다. `tools/mtp_full_backup.py`로 KSDK DB를 회수했다(KINDLE_ANNOTATION_OUTAGE.md §20).
- MTP 주의: Calibre가 자동 연결해 USB를 독점한다(`ioreg … UsbExclusiveOwner`). macOS `ptpcamerad`/`icdd`도 MTP를 잡는다 → 여는 동안 반복 kill.

**Véra 탈옥**
- 책 두 권(`fontcal.azw3`, `ks-5.19.6-jb.azw3` — 다운로드 페이지 스크립트의 `${device}-${firmware}-jb.azw3` 규칙)을 MTP로 `documents/`에 넣었다.
- **비행기 모드에서는 Véra 책이 흰 화면에서 멈췄다.** Wi-Fi를 켜고 다시 열자 성공했다(`privesc_marker.txt` `uid=0`, `libkh/`, `JAILBROKEN.txt`, jb.sh v2.7.0). → 공식 안내대로 Wi-Fi가 필요하다(실행 중 추가로 받는 것으로 추정).
- Véra 지원 범위(페이지 데이터, 12-30 기준): KS 5.17.1 ~ 5.20.3.0.2

**배포 (사용자 선택: 한글 자판, 텔넷 문서, Calibre 무선 연결 — 자동 업로드·표지 조명·컬렉션 제외)**
- 텔넷 없이 MTP만으로 했다.
  - `/mnt/us/emergency.sh` ← `tools/kindle_daemons/emergency_scribe.sh`
  - `/mnt/us/kingul_bundle.tar` ← `make_scribe_bundle.py`(kingul 0.5 s 패치, 두 데몬, Calibre 클라이언트+설정, py3_slim, 썸네일)
  - 첫 부팅 때 `emergency.sh`가 백그라운드로 풀고 데몬을 띄운다(`/mnt/us/kingul_boot.log`).
- 모든 MTP 쓰기는 `tools/mtp_put.py`(Delete+Send)로 하고, 다시 내려받아 sha256으로 대조했다.
  - `mtp-sendfile`은 이 기기에서 폴더를 못 찾는다(libmtp 미등록 기기 → PROPLIST 플래그 없음).
- **확인 (19:07)**: 텔넷 루트 192.168.0.38, `/etc/upstart/kmc.conf`가 `emergency.sh`를 부름, kingul·트리거 데몬 실행, 한글 입력 정상, Calibre 무선 연결 성공.
- **트리거 문서 형식 함정**: Scribe는 calibre가 만든 **옛 MOBI(KF7)를 "Unable to open item"으로 거부**했다(EBOK·PDOC 모두). **AZW3(KF8) + EXTH 501을 PDOC로 패치**한 판으로 바꾸자 열렸다. 기기 문서는 `telnet-15min.azw3`, `calibre-connect.azw3`.
- Calibre 상태(driveinfo/books.json)와 GitHub 토큰은 묶음에 넣지 않았다 — Scribe가 자기 기기 ID를 새로 만든다. Calibre는 무선 기기를 한 번에 하나만 받는다(Colorsoft와 동시 연결 불가).
