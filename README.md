# Kindle Clipping Extractor

Kindle 기기의 하이라이트·메모·북마크를 여러 형식에서 파싱해 JSON / CSV / Markdown / 텍스트로 내보내거나 Notion 데이터베이스에 직접 동기화하는 파이썬 스크립트.

---

## 전체 워크플로우

### A. 무인 온디바이스 자동 동기화 (FW 5.19.x+ / KSDK, 권장)

펌웨어 5.19.x 이후 어노테이션이 `.yjr` 대신 기기 내부 SQLite(`ksdk_annotation_v1.db`)로 이전됨에 따라, **USB 케이블과 맥 없이** 킨들에서 직접 원문을 추출해 GitHub Actions로 Notion에 자동 반영하는 파이프라인을 지원합니다.

```
킨들 (Colorsoft SE / FW 5.19.6 / Véra 탈옥)
  ├─ /mnt/us/emergency.sh (매 부팅 자동 실행 — ;log mrpi 불필요)
  ├─ kingul_daemon.sh    (한글 자판 0.5초 패치 + 1초 자동 부활)
  └─ ksdk_sync_daemon.sh (WiFi 연결 / 화면 전환 / 최대 30분 주기, 5분 쿨다운)
       ├─ /var/local/cc.db 로 5ms 만에 ASIN → .kfx 경로 조회
       ├─ 포터블 ARMv7 Python 3.12 + kfxlib 로 책당 1회만 파싱·캐싱
       └─ 변경 감지 시 clippings_full.tsv (원문·제목·저자·페이지·KL·챕터·색상·메모) 자동 커밋
               │
               ▼
  Private GitHub (jaewookahn/kindle-clippings-backup)
       └─ .github/workflows/sync-notion.yml (push 감지 자동 실행)
               │  skip_existing=True → 신규 클리핑만 생성 + 바뀐 책만 재렌더링
               ▼
       Notion 통합 Books DB + Clippings DB
```

- 상세 구성·실측 결과·트러블슈팅: [ON_DEVICE_AUTO_SYNC.md](ON_DEVICE_AUTO_SYNC.md)
- 배포 및 동기화 스크립트: `tools/kindle_daemons/`, `tools/sync_full_tsv_to_notion.py`
- KSDK 저장소 이전 조사 기록: [KINDLE_ANNOTATION_OUTAGE.md](KINDLE_ANNOTATION_OUTAGE.md)

**킨들 쪽 편의 기능 (2026-12-14)** — 모두 `/mnt/us/emergency.sh`로 부팅할 때 켜진다
- **Calibre 무선 연결 (USB 없이)**:
  - 킨들 홈의 "Calibre 무선 연결" 문서를 열면 맥 Calibre의 기본 *Wireless device connection*에 붙는다.
  - USB와 같게 동작한다: 전체 장서 목록, 보내기, 삭제(`.sdr` 포함). 받은 책은 `documents/calibre/`로 들어간다.
  - Calibre 플러그인 없이 동작하고, 킨들에 수신 포트도 열지 않는다.
  - 설계·검증·사용법: [CALIBRE_WIRELESS_PLAN.md](CALIBRE_WIRELESS_PLAN.md)
- **텔넷 켜기**: "텔넷 켜기 (15분)" 문서를 열면 텔넷이 15분 열렸다가 자동으로 닫힌다. `;log mrpi` 입력을 대신한다.
- **대기 화면 표지 조명**: 컬러 표지가 뜨면 평소 조명으로 1분 동안 켜 둔다.
- 상세: [ON_DEVICE_AUTO_SYNC.md](ON_DEVICE_AUTO_SYNC.md) §5

### B. USB 연결 로컬 동기화 (구형 펌웨어 / 수동 보충)

```
킨들 USB 연결
       │
       ▼
┌──────────────────────────────────────────────────────┐
│  소스 선택                                            │
│                                                      │
│  ① KFX + YJR (권장)        ② My Clippings.txt        │
│     .kfx + .sdr/*.yjr          (구형 포맷 / 삭제된   │
│     ↓                           전자책 보충용)        │
│     정확한 원문 복원              ↓                   │
│     한도 초과 없음               한도 초과 시 누락    │
└──────┬───────────────────────────┬───────────────────┘
       │                           │
       ▼                           ▼
  sync_kfx.py              sync_clippings_to_notion.py
  (자동 실행)                    (수동 보충)
       │                           │
       └──────────┬────────────────┘
                  ▼
        ~/.kindle_notion_sync.json
        (공유 상태 파일 — fingerprint 중복 방지)
                  │
                  ▼
           Notion 데이터베이스
```

---

## 스크립트 구성

| 스크립트 | 실행 방식 | 용도 |
|----------|-----------|------|
| `tui.py` | 대화형 | Textual TUI — 책 탐색·정렬·필터·표지/클리핑 미리보기·동기화 |
| `gui.py` | 대화형 | 맥 GUI 앱(PyQt6) — TUI 와 동일 기능, 독립된 창 |
| `sync_kfx.py` | 킨들 연결 후 자동 | KFX+YJR → Notion (메인 워크플로) |
| `sync_clippings_to_notion.py` | 수동 보충 | My Clippings.txt → Notion |
| `parse_clippings.py` | 단독 실행 | 단일 파일/디렉터리 파싱 후 파일 출력 |
| `sync_clippings.py` | 단독 실행 | My Clippings.txt 증분 동기화 (파일 출력 전용) |
| `recover_clippings.py` | 단독 실행 | My Clippings.txt 한도 초과 텍스트 복구 |
| `notion_create_db.py` | 1회 실행 | sync_kfx 가 기대하는 스키마로 Notion 데이터베이스 자동 생성 |
| `notion_refresh_covers.py` | 필요 시 | 기존 Notion 페이지 표지를 알라딘 표지로 일괄 교체(백필) |
| `tools/sync_full_tsv_to_notion.py` | GitHub Actions / 단독 | 온디바이스 `clippings_full.tsv` → Notion 통합 Books/Clippings DB 증분 반영 |
| `tools/kindle_daemons/` | 킨들 상주 데몬 | 부팅 자동화(`emergency.sh`), 한글 `kingul` 자동 부활, 온디바이스 KFX 추출·GitHub 푸시 |

---

## 대화형 TUI (`tui.py`)

`sync_kfx.py` 의 모든 기능을 키보드로 다룰 수 있는 Textual TUI. Catppuccin Frappé
(밝은 다크) 팔레트로 256-color 터미널에서 보기 좋게 렌더링된다.

```bash
python tui.py                                # 자동 감지
python tui.py --kindle "<경로>"              # 경로 직접 지정
```

### 구성

- **상단**: 그라데이션 로고 + 현재 키 힌트
- **Status Bar**: 현재 디바이스 / 책 개수 / 클리핑 책수 / Notion 업로드 책수 / last sync
- **Books Table**: 책 목록 — `제목 / 저자 / 포맷 / YJR / Notion / 최종수정`
- **Footer**: 키바인딩 표시

### 키바인딩

| 키 | 동작 |
|---|---|
| `↑/↓` | 책 이동 |
| `/` | 제목·저자·파일명 필터 (Esc 로 해제) |
| `Enter` | 클리핑 미리보기 모달 (표지 + 클리핑 표) |
| `s` | 동기화 옵션 모달 (dry-run / 파일 저장 / Notion 업로드 / reset) |
| `k` | Kindle 기기 변경 (여러 후보 감지 시) |
| `r` | 현재 필터 책의 제목 강제 재추출 (캐시 무효화) |
| `1`–`6` | 컬럼별 정렬 (제목/저자/포맷/YJR/Notion/최종수정), 같은 키 두 번 = 방향 토글 |
| `0` | 원래(stem) 정렬 |
| `q` | 종료 |

### 클리핑 미리보기

- 좌측 32 칸: **책 표지** — KFX 파일에 내장된 정품 표지(고해상도·오프라인) 우선,
  없으면 외부 검색(알라딘 → Yes24 → Google Books) 폴백
- 우측: 클리핑 표 (`# / 타입 / 색 / 페이지 / 위치 / 날짜 / 챕터 / 내용`)
- 타입 아이콘: 하이라이트 `✎`(노랑) / 노트 `✐`(초록) / 위치 `➤`(보라) / 북마크 `🔖`
- 색상: yellow/blue/pink/orange 등 배경색 chip 으로 시각화
- **챕터**: KFX 목차에서 추출한 breadcrumb (예: `제1장 › 1. 서론`)
- 북마크는 의미 없는 단일-문자 텍스트 대신 `—` 표시
- 내용은 CJK 셀 너비를 인식해 자동 워드랩 (`w` 로 토글)
- 클리핑 표도 `1`–`7` 로 컬럼 정렬 (`7` = 챕터)
- **검색**: `/` 로 검색창 열어 내용·챕터·타입·페이지 즉시 필터, `Esc` 로 해제

### 표지 렌더링 (터미널 호환성)

터미널에 따라 렌더러를 자동 선택한다. 그래픽 프로토콜 지원 여부가 화질을 좌우:

| 환경 | 렌더러 | 화질 |
|---|---|---|
| Ghostty / Kitty / WezTerm (tmux 밖) | Kitty 그래픽(TGP) | 선명 |
| Ghostty / Kitty / WezTerm + **tmux** | Kitty 그래픽(TGP, tmux passthrough) | **선명 (자동)** |
| 그래픽 불가 터미널 + tmux | half-block(컬러 문자) | 중간 — 셀 수만큼 해상도 |
| 기타 | AutoImage 자동 탐지 | 터미널에 따름 |

- **tmux 안에서도 자동 고화질**: Kitty 그래픽 터미널이면 textual-image 가 그래픽
  escape 를 tmux passthrough 봉투(`\033Ptmux;…`)로 감싸 통과시킨다. 앱이 시작 시
  현재 패널에 `tmux set -p allow-passthrough on` 을 자동 적용하므로 별도 설정 불필요.
- 그래픽 불가 터미널의 tmux 폴백은 **half-block 해상도 = 패널 셀 수**라, 패널을
  크게(40×28셀) 잡아 최대한 선명하게 한다. (UnicodeImage 는 색을 잃어 안 씀.)
- 수동 강제: `KINDLE_TUI_IMAGE` = `tgp` / `sixel` / `halfcell` / `unicode` / `auto`
- 표지 우선순위: **① KFX 내장 표지**(`get_cover_image_data`, 1500×2200급 고해상도)
  → ② 알라딘 cover500 → cover200. 모두 `~/.cache/kindle_covers/` 에 캐싱돼
  두 번째 열기부터 즉시 표시. 외부 URL 은 `~/.kindle_cover_cache.json` 에 캐싱

### 동기화 모달

- 옵션을 목적별 3개 섹션으로 그룹화:
  - **출력 대상**: 파일 저장(경로 지정) / Notion 업로드
  - **실행 모드**: 미리보기(dry-run) / 챕터 정보 다시 쓰기(`--rewrite-bodies`)
  - **상태 초기화 ⚠**: 로컬(`--reset`) / Notion(`--reset-notion`)
- 필터 적용 중이면 그 책들만 대상 (`--book` 으로 전달), 아니면 전체
- `sync_kfx.py --no-progress` 를 subprocess 로 호출, stdout 라인 스트리밍 (책별 색 구분)
- **실행 중**: 스피너 + "동기화 중…" 표시, `실행` 버튼 비활성 + `중단` 버튼으로 취소
- Notion 업로드 사용 시 `NOTION_TOKEN` + `NOTION_DB` 환경변수 필요

### 제목 캐시

KFX 메타데이터 추출은 kfxlib 호출이 권당 수백 ms 들기 때문에, 한 번 추출한 결과를
**절대 경로 → (제목, 저자, mtime, size)** 로 `~/.kindle_kfx_titles.json` 에 저장한다.
파일이 갱신되거나 교체되면 mtime/size 가 바뀌어 자동 무효화.

`sync_kfx.py --titles` 와 TUI 양쪽에서 공유 → 한 번 추출하면 이후엔 즉시.

---

## 맥 앱 「Kindle 관리」 (`gui.py`, 2026-12-14 개편)

```bash
python gui.py              # Kindle 관리 (기본)
python gui.py --legacy     # 옛 USB 클리핑 도구
python tools/make_app.py   # dist/Kindle Clippings.app (저장소의 gui.py 를 실행하는 런처)
```

| 탭 | 내용 |
|---|---|
| 서재 | 킨들 책 전체(제목·저자·형식·소속 컬렉션·클리핑 수·마지막 열람), 검색 |
| 컬렉션 | **체크 표**(책 × 컬렉션)와 **컬렉션별 보기**(넣기·빼기·새로 만들기·이름 바꾸기·삭제) → 「킨들에 적용」 |
| 클리핑 (킨들 TSV 보기) | GitHub `clippings_full.tsv`의 책별 하이라이트·메모. 읽기 전용이며 정본은 Notion Clippings DB |
| 상태 | 킨들→GitHub 마지막 업로드, Actions 결과, 킨들 데몬·배터리·로그 |

- **킨들 연결**: 새로고침이나 적용을 누르면 "킨들에서 「텔넷 켜기 (15분)」를 여세요"라는 안내가 뜨고, 열리면 자동으로 이어집니다. 작업이 끝나면 텔넷을 닫습니다.
- **컬렉션 적용**은 킨들 내부 카탈로그 API를 씁니다(킨들 화면에서 바꿀 때와 같은 경로).
  - 적용 전: 바뀌는 내용을 확인 창으로 보여 줍니다. 킨들 쪽에서 그사이 바뀌었으면 중단합니다.
  - 적용할 때: `~/kindle_annotation_backup/collections/`에 백업합니다.
  - 적용 후: 다시 읽어 대조합니다.
  - 되돌리기는 「도구 → 백업에서 컬렉션 되돌리기」.
- 설계·검증: [GUI_UPDATE_PLAN.md](GUI_UPDATE_PLAN.md), [KINDLE_COLLECTIONS_NOTES.md](KINDLE_COLLECTIONS_NOTES.md)
- **옛 USB 도구**(책 목록·클리핑 미리보기·`sync_kfx.py` 동기화)는 메뉴 「레거시」에 그대로 있습니다. PyQt6는 GPL이므로 배포 계획이 생기면 라이선스를 확인하세요.

---

## Notion 초기 설정

### 1. Integration 만들고 `NOTION_TOKEN` 얻기

1. https://www.notion.so/profile/integrations 접속
2. **New integration** 클릭 → 이름(예: `kindle-clipping`), 워크스페이스 선택 → Save
3. **Internal Integration Secret** 복사 — `secret_…` 또는 `ntn_…` 로 시작
4. 이 값이 `NOTION_TOKEN`

### 2. 데이터베이스 만들고 `NOTION_DB` 얻기

#### 방법 A — 스크립트로 자동 생성 (권장)

부모 페이지(아무 빈 페이지)만 만들고 거기에 integration 권한을 주면 끝:

1. Notion 에 빈 페이지 하나 만듦 (예: "Kindle")
2. 그 페이지 우상단 `…` → `+ Add connections` → 위에서 만든 integration 추가
3. 부모 페이지 URL 의 32자 hex 부분 복사
4. 실행:
   ```bash
   export NOTION_TOKEN=ntn_xxx
   python notion_create_db.py --parent <부모페이지ID-또는-URL통째로>
   # → export NOTION_DB=<생성된DB_ID> 한 줄 출력
   ```
5. 출력된 `export NOTION_DB=…` 줄을 그대로 실행하면 끝

또는 한 줄로:
```bash
export NOTION_DB=$(python notion_create_db.py --parent <부모페이지ID> --quiet)
```

스키마(아래 표)는 자동으로 들어가니 사용자가 컬럼 만들 필요 없음.

#### 방법 B — 수동 생성

빈 페이지에서 `+ New database` (Full page 추천). 아래 속성을 정확히 같은 이름으로 추가:

| 속성 이름 | 타입 |
|---|---|
| Title | 제목 (기본 생성됨) |
| Author | 텍스트 |
| Highlights | 숫자 |
| Last Highlighted | 날짜 |
| Last Synced | 날짜 |

만든 후 **데이터베이스 페이지 우상단 `…` → `+ Add connections` → 위에서 만든 integration 추가**. 이 단계 빼먹으면 API 가 권한 거부.

DB ID 는 URL 에서:

```
https://www.notion.so/<workspace>/<dbname>-1a2b3c4d5e6f7890abcdef1234567890?v=...
                                            └─────────── DB_ID ────────────┘
```

`?v=...` 뒷부분은 view ID 라 잘라낼 것. 하이픈은 있어도/없어도 됨.

### 3. 환경변수 등록

**권장 — `.env` 파일** (모든 스크립트가 자동 로드, `.gitignore` 처리됨)

```bash
cp .env.example .env
# 편집기로 NOTION_TOKEN, NOTION_DB 채우기
```

`.env` 가 있으면 `sync_kfx.py`, `tui.py`, `sync_clippings_to_notion.py`,
`notion_create_db.py`, `notion_refresh_covers.py` 가 실행 시 자동으로 읽는다.
CLI 인자(`--notion-token`, `--notion-db`)를 주면 그쪽이 우선.

**대안 — 셸 환경변수**

```bash
export NOTION_TOKEN=ntn_xxxxxxxxxxxxxxxxxx
export NOTION_DB=1a2b3c4d5e6f7890abcdef1234567890
```

두 값이 잡히면 TUI 의 동기화 모달이 "Notion 업로드" 를 자동 ON 으로 시작.

### 자주 막히는 곳

- **데이터베이스에 integration Connect 안 함** → `Object not found` / 권한 오류. 각 DB 마다 integration 권한 부여 필요
- **일반 페이지 vs 데이터베이스 페이지 혼동** — `+ New page` 가 아닌 `+ New database` 사용 (full-page DB 가 가장 안전)
- **URL 의 `?v=...` 같이 복사** → view ID 가 섞임. 32자 hex 부분만 떼어내야 함

설정 확인:

```bash
python sync_kfx.py --book <짧은stem> --notion-db $NOTION_DB --dry-run
```

---

## 메인 워크플로: KFX+YJR → Notion

### 파이프라인

```
킨들 마운트 감지
      │
      ▼
documents/ 스캔
      │  .kfx 파일마다 짝꿍 .sdr/*.yjr 탐색
      ▼
YJR 파싱 (char offset 기반 클리핑 위치)
      │
      ▼
fingerprint 비교 → 신규 항목만 선별
      │
      ▼
KFX에서 원문·페이지·챕터(목차)·Kindle Location 추출
      │  (kfxlib — Calibre KFX Input 플러그인 필요)
      ▼
파일 출력 (선택)  +  Notion 업로드 (선택)
      │
      ▼
상태 파일 업데이트 (~/.kindle_notion_sync.json)
```

### 실행

```bash
# 환경변수 설정 (한 번만)
export NOTION_TOKEN=secret_xxx
export NOTION_DB=your_database_id

# 동기화
python sync_kfx.py --notion-db $NOTION_DB
```

### 옵션

```
--notion-token TOKEN    Notion 통합 토큰 (NOTION_TOKEN 환경변수 대체 가능)
--notion-db DB_ID       Notion 데이터베이스 ID
--notion-state FILE     상태 파일 경로 (기본값: ~/.kindle_notion_sync.json)
--no-cover              책 표지 추가 안 함
-o FILE                 Notion과 별개로 파일에도 저장
-f FORMAT               출력 형식: json | csv | markdown | text
--dry-run               저장 없이 신규 항목 목록만 출력
--reset                 로컬 상태 초기화 후 전체 재동기화
--reset-notion          Notion 상태 파일도 비움 (페이지 중복 주의)
--rewrite-bodies        이미 동기화된 책도 Notion 페이지 본문을 통째로 다시 씀
                        (챕터 정보 등 포맷 변경 백필용; fingerprint·표지·속성 보존)
--list-books            documents/ 의 KFX 책 목록 + 클리핑 상태 출력
--titles                --list-books 에 KFX 메타데이터로 실제 제목·저자 표시
--refresh-titles        --titles 캐시 무시하고 강제 재추출
--title-cache FILE      제목·저자 캐시 경로 (기본값: ~/.kindle_kfx_titles.json)
--book PATTERN          특정 책만 처리 (stem substring, 여러 번 지정 가능)
--no-progress           tqdm 진행 바 끄고 책당 1줄 print (TUI·로그 캡처용)
--kindle PATH           킨들 마운트 경로 직접 지정 (생략 시 자동 감지)
--log FILE              로그 파일 경로 (기본값: kindle_sync.log)
--no-chapter-outline    클리핑 앞 챕터 목차를 넣지 않음 (아래 참고)
```

---

## 챕터 목차 (챕터별 페이지 범위)

> **상태: 실험적.** 없어도 나머지 파이프라인은 그대로 동작합니다.
> 제거 방법은 이 절 마지막을 참고하세요.

KFX 내장 목차(TOC)는 각 챕터의 **시작 위치**만 알려줍니다. 이걸 확장해
챕터마다 **페이지·Kindle Location 범위**를 계산하고, 클리핑 **앞**에 목차로 남깁니다.
나중에 하이라이트를 정리할 때 "이건 몇 장 얘기였나"를 되짚는 근거가 됩니다.

```
【목차 — 챕터별 범위】
일러두기  ·  p.2–5 · Loc 2–43
제1장 공산당선언  ·  p.12–62 · Loc 110–760
  1. 부르주아와 프롤레타리아  ·  p.13–32 · Loc 113–358
  3. 사회주의와 공산주의 문헌  ·  p.45–60 · Loc 532–729
    (1) 반동적 사회주의  ·  p.45–54 · Loc 534–649
```

출력되는 곳 (모두 클리핑 앞):

| 대상 | 형태 |
|---|---|
| Notion 본문 | 위와 같은 들여쓰기 목차 |
| JSON (`-f json`) | 책 dict 의 `"chapters"` 키 (`clippings` 앞) |
| Markdown (`-f markdown`) | `<details>` 접이식 목차 |

**Notion 주의**: Notion API 의 블록 추가는 **끝에만** 붙습니다. 따라서 목차는
페이지를 **새로 만들 때**와 **`--rewrite-bodies`** 때만 반영됩니다.
이미 있는 페이지에 넣으려면:

```bash
python sync_kfx.py --notion-db $NOTION_DB --book "책이름" --rewrite-bodies
```

### 챕터 끝을 정하는 규칙

KFX 는 부모 챕터와 그 첫 자식이 **같은 char offset** 을 가리키는 경우가 많습니다.
그래서 "다음 목차 항목까지"로 단순히 자르면 부모 챕터의 범위가 길이 0 이 됩니다.

> 챕터 끝 = **다음에 오는, 자기 자손이 아닌 목차 항목의 시작**

끝 페이지도 exclusive 경계가 아니라 **마지막 문자**로 조회합니다. 그러지 않으면
다음 챕터의 첫 페이지를 물고 들어갑니다.

### 구성 요소 (제거할 경우 여기만 보면 됨)

- `kindle/models.py` — `Chapter` 데이터클래스
- `kindle/ebook.py` — `build_chapter_ranges()` 와 헬퍼(`_page_label_at`, `_kl_at`, `_is_descendant`)
- `kindle/notion_export.py` — `format_chapter_outline()`, `format_chapter_range()`,
  `sync_to_notion(chapters_by_book=…)`
- `kindle/exporters.py` — `_chapter_dicts()`, `_chapter_outline_md()`,
  `sync_export_json_grouped/markdown(chapters_by_book=…)`
- `sync_kfx.py` — `chapters_by_book` 수집, `--no-chapter-outline`
- `tests/test_chapter_ranges.py`

클리핑 개별에 챕터 이름을 붙이는 `fill_clipping_chapters()` 는 **이 기능과 별개로**
원래 있던 것이라 함께 지우면 안 됩니다.

---

## 보충 워크플로: My Clippings.txt → Notion

KFX+YJR 파이프라인이 처리하지 못한 책(구형 포맷, 기기에서 삭제된 전자책 등)을 수동으로 보충합니다.

### 언제 필요한가

```
KFX+YJR 있음? ──Yes──→ sync_kfx.py 로 처리됨 (끝)
      │
      No
      │
      ▼
My Clippings.txt에 있음? ──Yes──→ sync_clippings_to_notion.py 로 보충
      │
      No
      │
      ▼
   해당 클리핑 복구 불가
```

### 실행

```bash
python sync_clippings_to_notion.py "My Clippings.txt" --notion-db $NOTION_DB

# 특정 책만
python sync_clippings_to_notion.py "My Clippings.txt" --notion-db $NOTION_DB \
    --book "채식주의자"

# KFX가 있으면 한도 초과 텍스트 복구 후 업로드
python sync_clippings_to_notion.py "My Clippings.txt" --notion-db $NOTION_DB \
    --kfx "book.kfx"

# 현재 동기화 현황 확인
python sync_clippings_to_notion.py "My Clippings.txt" --stats

# 업로드 없이 신규 항목 미리 보기
python sync_clippings_to_notion.py "My Clippings.txt" --notion-db $NOTION_DB \
    --dry-run
```

---

## 지원 입력 형식

| 파일 | 내용 |
|------|------|
| `My Clippings.txt` | 모든 Kindle 기기가 생성하는 표준 클리핑 텍스트 |
| `.yjr` | Kindle 사이드카 — 하이라이트·북마크·메모 (KFX/AZW3 전용) |
| `.yjf` | Kindle 사이드카 — 마지막 읽은 위치 |
| `.sdr/` | 위 두 파일이 들어 있는 사이드카 디렉터리 |
| `.apnx` | Amazon Page Number Index |
| `.mbp` | Mobipocket 어노테이션 바이너리 |

---

## Notion 데이터베이스 구조

아래 속성으로 데이터베이스를 만들어 주세요.

| 속성 이름 | 타입 |
|-----------|------|
| Title | 제목 |
| Author | 텍스트 |
| Highlights | 숫자 |
| Last Highlighted | 날짜 |
| Last Synced | 날짜 |

책당 하나의 페이지가 생성되며, 클리핑은 페이지 본문에 추가됩니다.

```
근대의 부르주아지 자체가 장구한 발전 과정의 산물이며…
* Location: 157–162, Page: 45, 2024-01-01 10:00:00, yellow

> NOTE:
이 부분이 핵심 논지
* Location: 42, 2024-01-01
```

---

## 중복 제거 방식

두 소스(KFX+YJR, My Clippings.txt)가 **같은 상태 파일**(`~/.kindle_notion_sync.json`)을 공유합니다.

```
클리핑 fingerprint = SHA-1(책제목 | 타입 | 위치시작 | 위치끝)
```

```
sync_kfx.py          sync_clippings_to_notion.py
     │                          │
     └──────────┬───────────────┘
                ▼
   ~/.kindle_notion_sync.json
   {
     "books": {
       "책제목": {
         "notion_page_id": "abc...",
         "synced_fingerprints": ["sha1hash", ...]
       }
     }
   }
```

- 위치가 같으면 소스가 달라도 같은 fingerprint → 중복 업로드 없음
- Notion Highlights 카운트 비교(구 방식) 대신 위치 기반으로 판단

---

## KFX 텍스트·페이지·Location 추출

`.kfx` 파일이 있을 경우 Calibre의 **KFX Input 플러그인**(`kfxlib`)을 이용해 하이라이트 원문·출판사 페이지 번호·Kindle Location 번호를 추출합니다.

### 의존성

```
/Applications/calibre.app/Contents/MacOS/ebook-convert
~/Library/Preferences/calibre/plugins/KFX Input.zip
```

플러그인이 없으면 텍스트·페이지 추출을 건너뛰고 나머지는 정상 동작합니다.

---

## 단일 파일 파싱

```bash
# .sdr 폴더 파싱
python parse_clippings.py "Book.sdr/" -o clippings.md -f markdown

# ebook 경로 직접 지정
python parse_clippings.py "Book.sdr/" -o clippings.md --ebook "Book.kfx"

# My Clippings.txt
python parse_clippings.py "My Clippings.txt" -o clippings.json

# 디렉터리 전체 스캔
python parse_clippings.py clippings/ -o all.csv -f csv
```

---

## 한도 초과 텍스트 복구

My Clippings.txt에서 한도 초과된 클리핑을 KFX 파일로 복구합니다.

```bash
python recover_clippings.py "My Clippings.txt" book.kfx -o recovered.json
python recover_clippings.py "My Clippings.txt" book.kfx --book "책 제목" -o out.md
```

---

## 예제

`examples/` 폴더에 실제 KFX 책(공산당선언)의 `.kfx` 원본, `.sdr` 사이드카, 파싱 결과 마크다운이 포함되어 있습니다.

```bash
python parse_clippings.py \
    "examples/gongsandangseoneon - kareul mareukeuseu _ peurideurihi enggelseu.sdr/" \
    -o out.md -f markdown
```

---

## 향후 계획

- **Notion 표지에 KFX 내장 표지 사용** — 현재 Notion 페이지 커버는 외부 URL(알라딘)
  참조 방식이라, KFX 파일에 내장된 정품 고해상도 표지를 못 쓴다. Notion File Upload
  API(2025) 로 이미지 바이트를 업로드(multipart → `file_id` 참조)하면 "내가 가진
  정확한 표지" 를 Notion 에도 박을 수 있다. 2단계 업로드라 구현 복잡도가 올라감.

---

## 개발 노트 & 관련 문서

- [ON_DEVICE_AUTO_SYNC.md](ON_DEVICE_AUTO_SYNC.md) — 킨들 온디바이스 원문 추출, 한글 자판(`kingul`) 안정화, Private GitHub → GitHub Actions 무인 Notion 동기화 구축 및 운영 가이드
- [KINDLE_ANNOTATION_OUTAGE.md](KINDLE_ANNOTATION_OUTAGE.md) — FW 5.19.x KSDK 저장소 이전 원인 규명 및 회수 기록
- [CLIPPINGS_DB_TRIAL.md](CLIPPINGS_DB_TRIAL.md) — 통합 Books DB + Clippings DB 전환 및 검증 기록
- [DEVLOG.md](DEVLOG.md) — 초기 역공학 과정과 발견 사항

---

## 관련 저장소

| 저장소 | 설명 |
|---|---|
| [jaewookahn/kindle-clipping-extractor](https://github.com/jaewookahn/kindle-clipping-extractor) | 메인 도구 · 킨들 온디바이스 데몬 스크립트 · 파서/TUI/GUI (현재 저장소) |
| [jaewookahn/kindle-clippings-backup](https://github.com/jaewookahn/kindle-clippings-backup) *(Private)* | 킨들이 자동 푸시하는 `clippings_full.tsv` 백업 및 GitHub Actions → Notion 무인 동기화 워크플로 |
| [jaewookahn/kindle_korean_tools](https://github.com/jaewookahn/kindle_korean_tools) | Calibre EPUB → KFX 변환 시 한글 폰트 폴백 보정 플러그인 |
| [hy1o/kingul](https://github.com/hy1o/kingul) | 킨들 한글 자판 조합 데몬 원본 프로젝트 |
| [astral-sh/python-build-standalone](https://github.com/astral-sh/python-build-standalone) | 킨들 온디바이스 포터블 ARMv7 Python 3.12 런타임 소스 |
