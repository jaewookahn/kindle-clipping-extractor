# 온디바이스 한글 자판 안정화 & 무인 클리핑 자동 동기화 (Kindle 5.19.6)

작성일: 2026-12-02  
대상 기기: Kindle Colorsoft SE (FW 5.19.6, Véra 탈옥)

## 1. 전체 구조 (케이블·맥 불필요)

```
[Kindle Colorsoft 5.19.6]
  ├─ /etc/upstart/kmc.conf (Véra 기본 등록) → 매 부팅(framework_ready)마다 /mnt/us/emergency.sh 실행
  ├─ /mnt/us/kingul/kingul_daemon.sh
  │    └─ keyboard.conf(Korean) 자동 복구 + kingul(0.5초 패치) 1초 자동 부활(respawn)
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
- 평상시 `telnetd`(2323 포트)는 닫아 두고, 디버깅 필요 시에만 `;log mrpi`로 임시 개방.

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
| `tools/kindle_daemons/deploy.py` | 텔넷 경유 일괄 배포 및 SHA-256 검증 스크립트 |
| `tools/sync_full_tsv_to_notion.py` | `clippings_full.tsv` → Notion Clippings/Books DB 증분 동기화 (`skip_existing=True`) |

---

## 4. 운영·트러블슈팅

- **인증 토큰**: 기기 `/mnt/us/kingul/github_sync.conf`에는 `jaewookahn/kindle-clippings-backup` 1개 레포의 `Contents: Read and write` 권한만 부여한 Fine-grained PAT 저장 (로컬 저장소 미포함).
- **GitHub Actions Secrets**: `NOTION_TOKEN`, `NOTION_CLIPPINGS_DB`, `NOTION_BOOKS_DB` 등록 완료.
- **수동 강제 동기화**: GitHub Actions 탭에서 `Sync Kindle Clippings to Notion` → `Run workflow` (`dry_run` 선택 가능).
- **긴급 비활성화**: USB 연결 또는 텔넷에서 `/mnt/us/emergency.sh`를 삭제하고 재부팅하면 모든 사용자 데몬이 중단됨 (루트 파티션 무수정).
- **로그 위치 (기기 내)**:
  - 한글 데몬: `/mnt/us/kingul/daemon.log`
  - GitHub 업로더: `/mnt/us/kingul/sync.log`
