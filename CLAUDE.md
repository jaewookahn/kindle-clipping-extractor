# CLAUDE.md — Kindle Clipping Extractor

## 프로젝트 개요

Kindle 기기 클리핑을 파싱해 Notion에 동기화하는 파이썬 툴.  
두 개의 독립적인 소스 파이프라인이 하나의 Notion 데이터베이스로 합쳐진다.

---

## 패키지 구조

```
kindle/
├── models.py          — Clipping, Chapter, APNXInfo 데이터클래스
├── ebook.py           — kfxlib 로딩(_kfxlib_context), KFX 텍스트·페이지·TOC 추출
├── device.py          — 킨들 마운트 자동 감지 + libmtp ctypes MTP 백엔드
├── scanner.py         — 디렉터리 재귀 스캔 → 모든 파서 디스패치 (scan_path)
├── exporters.py       — export_* (parse_clippings용) / sync_export_* (sync용)
├── notion_export.py   — Notion 동기화 (_NotionAPI·fingerprint·상태 파일)
├── title_cache.py     — KFX 메타데이터(제목·저자·**asin**) 디스크 캐시
├── clip_loader.py     — load_book_clippings() — tui.py·kindle_gui 공유 클리핑 로드 파이프라인
├── covers.py          — load_book_cover() — tui.py·kindle_gui 공유 표지 조회·캐싱
├── fileprovider.py    — MacDroid File Provider 낡은 캐시 우회 (materialize)
├── ksdk.py            — KSDKAnnotations DB 파서 (5.19.x 새 저장소, §16) — PRE-KL char offset
├── wifi.py            — WifiReceiver — 기기가 curl 로 DB 를 푸시하면 받는 일회용 LAN 수신기
├── device_shell.py    — 킨들 텔넷 루트 셸(2323, 문서 트리거로만 열림) — 분리 마커 출력 파싱·업로드 (2026-12-14)
├── ccat.py            — 킨들 카탈로그(127.0.0.1:9101, AuthToken=/tmp/session_token, 기기 안 curl): 스냅샷·컬렉션 변경
├── collection_plan.py — 컬렉션 작업본→계획→명령(순수 로직). 삭제는 비우기→종류 지정 삭제만 동작
├── clippings_source.py — GitHub clippings_full.tsv 읽기 전용 보기(정본은 Notion)
├── cli.py             — parse_clippings.py 의 실제 구현 (argparse + 파싱 흐름)
├── __main__.py        — `python -m kindle` 진입점 → cli.main()
└── parsers/
    ├── __init__.py     — 파서 4종 re-export
    ├── my_clippings.py — My Clippings.txt 파서, is_limit_exceeded()
    ├── yjr.py          — YJR/YJF 바이너리 파서 (TLV, char offset)
    ├── apnx.py         — APNX 페이지 인덱스 파서
    └── mbp.py          — MBP 어노테이션 파서

kindle_gui/                  — 맥 GUI 앱(PyQt6). kindle/ 를 그대로 in-process import.
├── manager_window.py  — 기본 창 「Kindle 관리」(서재·컬렉션·클리핑·상태, 2026-12-14). 옛 USB 앱은 레거시 메뉴
├── device_link.py     — 텔넷 대기·스냅샷·컬렉션 적용(백업·대조·책 항목 안전망)·데몬 상태
├── main_window.py     — MainWindow (책 목록·필터·정렬·상태바) — tui.py KindleTUI 대응
├── clipping_dialog.py — ClippingDialog (미리보기·검색·표지·정렬) — ClippingPreview 대응
├── sync_dialog.py     — SyncDialog — sync_kfx.py 를 QProcess 로 실행 (subprocess, TUI 와 동일)
├── device_picker.py   — DevicePickerDialog — KindlePicker 대응
├── widgets.py          — SortItem (숫자·날짜 컬럼용 정렬 래퍼, 여러 화면 공유)
└── workers.py          — QThreadPool 워커 헬퍼 (스캔·클리핑·표지 로드를 항상 백그라운드로)

sync_kfx.py                  — 메인 워크플로 (KFX+YJR → Notion). --titles, --refresh-titles,
                               KSDK 모드: --ksdk-db, --wifi, --wifi-port, --wifi-bind, --wifi-timeout
tui.py                       — Textual TUI (책 목록 + 클리핑 미리보기 + sync 옵션 모달)
gui.py                       — 맥 GUI 앱 진입점 (kindle_gui 래퍼, PyQt6)
sync_clippings_to_notion.py  — 보충 워크플로 (My Clippings.txt → Notion)
parse_clippings.py           — 단일 파일/디렉터리 파싱 후 파일 출력 (kindle.cli 래퍼)
sync_clippings.py            — My Clippings.txt 증분 동기화 (파일 출력 전용, Notion 없음)
recover_clippings.py         — 한도 초과 텍스트 KFX 복구
notion_create_db.py          — 필요한 스키마로 Notion DB 생성 (raw REST)
notion_refresh_covers.py     — 기존 Notion 페이지의 표지만 일괄 재검색·교체

tests/  — pytest. fixture 는 examples/ 의 실제 KFX 사용
```

**진입점은 9개** (`*.py` 루트). 그중 `.env` 를 읽는 것은 6개 —
`sync_kfx`, `tui`, `gui`, `sync_clippings_to_notion`, `notion_create_db`, `notion_refresh_covers`.

**TUI 와 GUI 는 백엔드를 공유한다.** `kindle/clip_loader.py`·`kindle/covers.py`가
UI 프레임워크에 안 묶인 순수 함수로, `tui.py`(Textual)와 `kindle_gui/`(PyQt6)가
둘 다 그대로 호출한다. 동기화 실행 로직은 재구현하지 않았다 — `kindle_gui/sync_dialog.py`
도 TUI 의 `SyncOptions`와 마찬가지로 `sync_kfx.py`를 subprocess(`QProcess`)로 그대로 부른다.

---

## 🚨 2026-08-25 이후 신규 클리핑 수집 불가 (KSDK 저장소 이전 — 사양 변경)

Colorsoft·Scribe 두 기기 모두 하이라이트를 `.yjr` 과 `My Clippings.txt` 어디에도
쓰지 않는다. 기기 화면에는 보인다. 사이드카는 생성되지만 어노테이션이 0개인
껍데기(215B, sha `622b97111511` — **책이 달라도 동일**)이고, 킨들이 이를
`.bad_file` 로 격리하고 재생성하는 루프를 돈다.

**원인은 `;dm` 로그로 완전 규명 (2026-09-19, 문서 §14.12)**: 어노테이션 저장소가
**의도적으로 KSDK 신규 경로** `/mnt/us/system/ksdk/.annotations/<account>/`
(SQLite DB)로 이전됐다 (웨브랩 `KSDKANNOTATIONS_*` T1 코호트 단계적 적용,
`/var/local/ENABLE_INIT_KSDK_SYNC_CLIENT` 존재 = 활성). 구 journal·사이드카
경로는 명시적 차단/격하 (`skipping Kindle journal write`,
`loadLegacySideCar()` 읽기 전용). `.bad_file` 격리 루프(§14.10)는 이 변경의
**부수 증상**이다.

**회수는 완료 (2026-09-19, §16)**: Véra 탈옥(≤5.19.6 지원, 브라우저 기반)으로
루트 획득 → `;log` 스크립트 교체 트릭으로 `ksdk_annotation_v1.db` 전체 확보.
08-25 이후 **839개 전량 생존**, 2015년분까지 포함. 5.19.x 에서 MRPI/KUAL
등 커뮤니티 ELF 바이너리는 못 도는 문제가 있다 (셸 스크립트 경로만 살아 있음).

- 사이드로드 어노테이션은 `nonsyncable_annotations` 테이블 — **클라우드 동기화
  대상이 아니다** (§14.13 기각 확정).
- **남은 것**: ① `kindle/` KSDK DB 파서 (§16.3 해독 완료 — `shortPosition` 이
  YJR 과 같은 **PRE-KL char offset** 이라 기존 fill 파이프라인·fingerprint
  체계와 그대로 호환. `My Clippings.txt` 는 POST-KL 이라 교차 dedup 은 여전히
  불가) ② **Scribe 회수 완료 (2026-12-30)** — Scribe 는 MTP 로 `system/` 을 노출해 탈옥 없이 `tools/mtp_full_backup.py` 로
  KSDK DB 를 받았다(하이라이트 6,881건, `~/kindle_annotation_backup/ksdk-recovered-scribe-20261230/`, OUTAGE §20). 초기화 금지는 유지
  ③ MRPI/KUAL ELF 문제 — noexec 아님(4개 위치 전부 실행 확인), 커뮤니티
  바이너리의 라이브러리 비호환으로 확정(미해결). 셸 스크립트 경로와
  WiFi 푸시(curl -T)는 동작.
- **파서·MacDroid·MTP 모두 무고하다** (MTP 원본과 바이트 대조 완료).

### ⚠️ KSDK DB 에 대한 흔한 오해 두 가지 (§17 에서 전수 확인)

1. **`device_name` 으로 기기를 구분할 수 없습니다.** 하이라이트·북마크·노트에는
   그 필드가 **한 건도 없습니다** (dataset 8 `last_read` 전용). 값도 사용자 지정
   이름이라 불안정하고 `Local`·`another device` 같은 플레이스홀더가 섞입니다.
   불변 식별자(시리얼 등)는 DB 에 없습니다. → **삭제 탐지 금지 유지.**
2. **`book_data.asin` 의 값은 ASIN 이 아닙니다.** 장서의 98.5% 가 사이드로드
   (PDOC 140권)라 기기 생성 32자 내부 ID 이고, 진짜 ASIN 을 가진 책은 **4권뿐**
   입니다. `asin:` 기반 book_key 는 KSDK 로도 되살아나지 않습니다.

`book_id` 문자열은 **파싱하지 마십시오** — id 가 UUID 인 경우가 있어 첫 `-` 로
자르면 깨집니다. `serialized_payload` 의 `book_data` 에서 꺼내면 됩니다.

→ 전체 조사 기록·측정값·기각된 가설은 **`KINDLE_ANNOTATION_OUTAGE.md`**  
→ **2026-12-02 무인 파이프라인 완성**: 킨들 온디바이스(포터블 ARMv7 Python 3.12 + `kfxlib` + `/var/local/cc.db`)에서 원문 포함 `clippings_full.tsv`를 추출해 Private GitHub(`jaewookahn/kindle-clippings-backup`)으로 자동 푸시하고, GitHub Actions가 Notion Clippings/Books DB에 증분 반영한다 (한글 자판 `kingul` 자동 부활 및 `/mnt/us/emergency.sh` 부팅 자동화 포함). 상세는 **`ON_DEVICE_AUTO_SYNC.md`**.
→ **2026-12-14 추가**: `emergency.sh`가 부팅 때 띄우는 데몬이 4개가 됐다 — kingul, KSDK 업로드, **표지 조명**(`cover_light_daemon.sh`), **문서 트리거**(`telnet_trigger_daemon.sh`).
- **문서 트리거:** 킨들 홈의 문서 "텔넷 켜기 (15분)"는 텔넷을 15분 연다. "Calibre 무선 연결"은 `tools/calibre_wireless/` 클라이언트로 맥 Calibre에 USB처럼 붙는다.
- **텔넷은 필요할 때만 열고, 작업이 끝나면 닫는다**(사용자 결정). 닫는 법: `date +%s > /var/run/telnet_trigger.deadline`
- **기기 작업 스크립트:** `tools/calibre_wireless/device_round.py`
- **맥 VPN:** 켜져 있으면 킨들에는 이 맥이 Synology NAS(192.168.1.142)로 보인다.
- 상세: `ON_DEVICE_AUTO_SYNC.md` §5, `CALIBRE_WIRELESS_PLAN.md`

---

## ⚠️ MacDroid 로 연결했을 때 클리핑이 안 보이면

**킨들은 같은 책에 이름 규칙 두 개를 쓴다.** 한글 이름으로만 찾으면 껍데기를 본다:

| 형태 | 예 | 내용 |
|---|---|---|
| 한글 + ASIN | `먼저 온 미래_W48DPCW9….sdr` | **비어 있음 (껍데기)** |
| 로마자 `제목 - 저자` | `meonjeo on mirae - janggangmyeong.sdr` | 실제 `.kfx` + `.yjr` |

그 다음, 로마자 폴더를 봐도 `.yjr` 이 없을 수 있다. MacDroid 의 File Provider 가
`.sdr` 내용을 **낡은 `childItemCount` 캐시로** 답하기 때문이다. `readdir`·
`getattrlistbulk`·이름 직접 `stat` 이 **전부 같은 낡은 값**을 본다 (셋 다 실측 확인).
Finder 로 폴더를 *열* 때만 재열거가 일어난다.

→ `kindle/fileprovider.py` 의 `materialize()` 가 `NSFileCoordinator` 로 재열거를
요청한다. `load_book_clippings()` 가 YJR 이 안 보일 때 자동 호출한다.
목록의 YJR 수치까지 고치려면 `list_kfx_books(materialize_stale=True)`
(GUI 툴바 "숨은 클리핑 찾기"). 권당 대기가 있어 기본값은 꺼져 있다.

⚠️ **쓰기도 기기에 도달하지 않는다** (2026-09-19 MTP 실측, 문서 §16.8).
마운트로 쓴 파일은 File Provider 로컬 캐시에만 남고 기기에 플러시되지 않는다.
**기기 파일 변경은 MTP 직접 쓰기(Delete + Send)만 신뢰 가능.** MacDroid 를
다시 켜면 캐시된 옛 내용이 기기를 덮을 수 있으므로, 재기동 후엔 MTP 재검증.
(같은 프로세스에서 MTP 세션을 두 번 열면 `libusb_claim_interface() = -3` —
`close()` 가 의도적으로 릴리스하지 않는다. 검증은 별도 프로세스로.)

**Finder 를 자동으로 여는 코드는 일부러 안 넣었다** (사용자가 명시적으로 뺐다 —
일괄 처리 때 창이 수십 번 떴다). 그래서 `materialize()` 는 실패할 수 있고,
그때는 `HINT` 문구로 "Finder 에서 한 번 열어보라"고 안내한다.
⚠️ 코디네이트 읽기가 실제로 통하는지는 **미검증** — Finder 로 여는 것만 확실히
확인됐다. 검증하려면 아직 안 채워진 `.sdr` 이 있는 기기가 필요하다.

**MTP 직접 읽기(`mtp_direct_session`)는 대안이 아니다** — MacDroid 가 USB 를
점유해 `libusb_claim_interface() = -3` 로 실패한다. 둘은 상호 배타적.

가려진 책을 찾는 법: `My Clippings.txt` 는 append-only 라 파일이 가려져도 남는다.
"My Clippings 에는 있는데 `.sdr` 에 YJR 이 없는 책"을 뽑으면 정확히 집어낼 수 있다.

자세한 조사 기록은 `DEVLOG.md` 11절.

---

## 핵심 데이터 모델

```python
@dataclass
class Clipping:
    book_title: str = ""
    author: str = ""
    clip_type: str = ""             # "highlight" | "note" | "bookmark" | "last_position"
    page: Optional[int] = None
    location_start: Optional[int] = None   # ⚠️ 좌표계 주의 (아래)
    location_end: Optional[int] = None
    added_date: Optional[str] = None
    content: str = ""               # 색상은 "[yellow] 본문" 처럼 접두사로 붙음
    source_file: str = ""
    recovered: bool = False         # True이면 KFX에서 한도 초과 텍스트 복구됨
    chapter: Optional[str] = None   # TOC breadcrumb ("1장 › 1.1 서론"), KFX 전용
```

- **`location_start/end`** — 파이프라인 위치에 따라 의미가 바뀐다.
  YJR 파싱 직후에는 **KFX char offset**, `fill_clipping_kindle_locations()` 이후에는
  **Kindle Location 번호**. `My Clippings.txt` 파서는 처음부터 Location 번호를 넣는다.
  이 차이가 fingerprint 문제의 원인 → "Notion 상태 파일" 절 참조.
- **`added_date`** — KFX+YJR 경로만 `"YYYY-MM-DD HH:MM:SS"` 로 정규화된다.
  `My Clippings.txt` 는 로캘 문자열이 그대로 들어간다 (미해결 이슈 3번).

---

## 두 파이프라인 비교

| | KFX+YJR (`sync_kfx.py`) | My Clippings.txt (`sync_clippings_to_notion.py`) |
|---|---|---|
| 트리거 | 킨들 연결 후 자동 | 수동 실행 |
| 텍스트 정확도 | 원문 그대로 (char offset) | 한도 초과 시 누락 |
| 메타데이터 | 페이지·Location 완전 | Location만, 저자 없을 수 있음 |
| 챕터·목차 | 지원 (KFX TOC) | 없음 |
| 날짜 | `"YYYY-MM-DD HH:MM:SS"` 정규화 | 로캘 문자열 그대로 (미해결) |
| 대상 | KFX/AZW3 포맷 | 모든 포맷 (구형 포함) |

---

## Notion 상태 파일

- 경로: `~/.kindle_notion_sync.json`
- 두 파이프라인이 **공유** (단, 아래 "좌표계" 주의 — 현재 교차 소스 dedup 은 미작동)
- fingerprint = `SHA-1(book_title|clip_type|location_start|location_end)`

```json
{
  "books": {
    "책제목": {
      "notion_page_id": "abc...",
      "synced_fingerprints": ["sha1hash", ...]
    }
  }
}
```

`kindle/notion_export.py` 의 `fingerprint()`, `load_state()`, `save_state()` 가 관리한다.

### ⚠️ fingerprint 좌표계 (PRE-KL vs POST-KL)

`location_start/end` 가 **어느 시점의 값이냐**에 따라 완전히 다른 해시가 나온다.

```
YJR 파싱 직후   location_start = 5391   (KFX char offset)   ← PRE-KL
KL 변환 후      location_start = 113    (Kindle Location)   ← POST-KL
```

`sync_kfx` 는 비싼 KFX 추출 **전에** 신규 항목을 걸러야 하므로 `seen_keys` 에
PRE-KL 을 쓴다 (KL 번호는 추출 후에야 나온다). `sync_to_notion(clip_fps=…)` 로
그 값을 그대로 넘겨 Notion 상태 파일도 PRE-KL 로 맞춘다.

**`clip_fps` 는 `clippings` 와 위치가 1:1 대응해야 한다.** 클리핑만 정렬하면
짝이 어긋나 엉뚱한 fingerprint 가 저장되고 dedup 이 통째로 깨진다. 반드시 함께
정렬할 것 (`sync_kfx.py` 의 `_paired`). `sync_to_notion` 에 길이 불일치 가드가 있다.

**미해결**: `My Clippings.txt` 의 location 은 애초에 POST-KL 이라, 같은 하이라이트라도
`SHA1("책|highlight|5391|17951")` vs `SHA1("책|highlight|113|358")` 로 절대 안 맞는다.
→ 상태 파일을 공유해도 **소스가 다르면 중복 제거가 안 된다.** 책 제목도 소스마다
달라서(KFX 메타데이터 vs My Clippings 제목 줄) 안정적인 `book_id` 가 선결 과제.
자세한 내용은 `DEVLOG.md` 7절.

`--rewrite-bodies` (sync_kfx) / `sync_to_notion(rewrite=True)` 는 dedup 을 무시하고
각 책의 Notion 페이지 본문을 통째로 지운 뒤 다시 쓴다 (`_rewrite_page_body`).
챕터 정보 등 포맷 변경을 기존 페이지에 백필할 때 사용. fingerprint·표지·속성은 보존.

---

## Notion 클라이언트 (`_NotionAPI`)

`kindle/notion_export.py`. `requests.Session` 기반이며 **notional 은 쓰지 않는다**.

- **429**: `Retry-After` 헤더를 그대로 존중. **5xx**: 지수 백오프 + 지터.
  Notion 은 integration 당 평균 3 req/s. `--rewrite-bodies` 는 블록을 하나씩
  지우므로 권당 수백 요청이 나가 재시도가 없으면 중간에 끊긴다.
- 4xx(429 제외)는 재시도하지 않고 즉시 반환한다.

**title 속성은 `rich_text` 필터로 매칭되지 않는다** (조회가 늘 비어 같은 책의
페이지가 중복 생성됨):

```python
{"filter": {"property": "Title", "title": {"equals": title}}}   # ✅
```

블록 payload 는 직접 만든다. 본문은 `_split_chunks()` 로 2000자 이하로 쪼갠다
(Notion rich_text 한도). `cut <= 0` 판정 필수 — `max_len` 구간 첫 문자가 `\n` 이면
`rfind` 가 0 을 반환해 무한 루프에 빠진다.

`_update_page_properties(highlight_count=None)` 이면 `Highlights` 를 건드리지 않는다.
증분 sync 는 "새 클리핑" 수만 알아서, 그대로 쓰면 기존 누적 카운트를 덮어쓴다.

---

## 표지 캐시

- 이미지 파일 캐시(TUI): `~/.cache/kindle_covers/`
  - KFX 내장 표지: `kfx_<sha1(path|mtime|size)>.jpg`
  - 외부 다운로드: `<sha1(url)>.jpg`
- URL 캐시: `~/.kindle_cover_cache.json` — `(title|author) → url`, hit 만 디스크 저장
- **TUI 우선순위**: ① KFX 내장 표지(`extract_kfx_cover` → `get_cover_image_data`,
  고해상도·오프라인·정확) → ② 알라딘 `cover500` → `cover200` → Yes24 → Google Books
- **Notion 표지**: 외부 **URL** 방식(`ExternalFile[url]`, `_get_cover_url`).
  이미지 바이트 업로드가 아니라 알라딘 등 공개 URL 참조. KFX 내장 표지는
  호스팅 URL 이 없어 Notion 에는 못 씀 (TUI 전용)
  - 계획: Notion File Upload API 로 내장 표지 업로드 → 커버 지정 (README 향후 계획)
- 표지 렌더러: tmux 안=HalfcellImage, Ghostty/Kitty/WezTerm=TGPImage,
  그 외 AutoImage. `KINDLE_TUI_IMAGE` 로 강제 가능 (`ClippingPreview._image_widget_cls`)

---

## 제목 캐시

- 경로: `~/.kindle_kfx_titles.json`
- kfxlib 로 추출한 제목·저자를 절대 경로 키로 보관
- 무효화: 파일의 `mtime` 또는 `size` 가 캐시와 다르면 자동 재추출
- `sync_kfx.py --titles` (list 표시) 및 `process_book` (sync 시 메타데이터) 양쪽에서 공유
- 강제 재추출: `--refresh-titles`

```python
# kindle/title_cache.py
load_cache(path) -> dict
get_or_extract(cache, kfx_path, extractor, refresh=False) -> {"title", "author"}
save_cache(path, cache)
```

---

## kfxlib 로딩 방식

`kindle/ebook.py` 의 `_kfxlib_context()` 컨텍스트 매니저 사용.  
Calibre KFX Input 플러그인 ZIP에서 `kfxlib/` 폴더를 임시 디렉터리에 추출한 뒤  
`sys.path` 에 추가하고, 종료 시 제거·삭제한다.

플러그인 경로 탐색 순서 (`_KFX_PLUGIN_PATHS`):
1. `~/Library/Preferences/calibre/plugins/KFX Input.zip` (macOS)
2. `~/.config/calibre/plugins/KFX Input.zip` (Linux)

플러그인 없으면 텍스트·페이지 추출을 건너뛰고 나머지는 정상 동작.

---

## YJR 파싱 파이프라인 순서 (변경 금지)

`kindle/parsers/yjr.py` → `kindle/ebook.py` 호출 순서가 고정되어 있다.  
순서를 바꾸면 char offset이 잘못된 위치를 가리킨다.

```
parse_yjr()                  # char offset 기반 클리핑 위치 추출
  → fill_clipping_text()     # char offset으로 원문 슬라이싱
  → fill_clipping_pages()    # APNX 페이지 번호 매핑
  → fill_clipping_chapters() # TOC breadcrumb 매핑 (KFX $389 nav → $212)
  → fill_clipping_kindle_locations()  # Kindle Location 번호 변환
```

`fill_clipping_chapters()` 도 raw char offset 을 쓰므로 반드시
`fill_clipping_kindle_locations()` **이전**에 호출한다 (페이지 매핑과 동일 제약).
`extract_kfx_info()` 는 `(page_map, kl_offsets, book_text, toc)` 4-tuple 을 돌려준다.
`toc` 는 `[(char_offset, breadcrumb), …]` — breadcrumb 은 중첩 챕터를 ` › ` 로 연결.

`build_chapter_ranges(toc, page_map, kl_offsets, text_len)` 도 **KL 변환 전**에
호출한다 (page_map·kl_offsets 와 좌표계를 맞춰야 함).

---

## 챕터 범위 (Chapter)

`kindle/models.py` 의 `Chapter` — 각 TOC 항목이 차지하는 페이지·Location 범위.

```python
Chapter(title="제1장 › 1. 부르주아와 프롤레타리아",  # breadcrumb
        char_start=5391, char_end=17951,
        page_start=13, page_end=32,
        location_start=113, location_end=358)
c.level  # 중첩 깊이 (breadcrumb 의 " › " 개수)
c.leaf   # breadcrumb 마지막 조각
```

**챕터 끝 = "다음에 오는, 자기 자손이 아닌 TOC 항목의 시작"**.
KFX 는 부모 챕터와 첫 자식이 같은 char offset 을 가리키는 경우가 많아,
단순히 "다음 항목까지"로 자르면 부모 범위가 길이 0 이 된다.

출력 위치 (모두 클리핑 **앞**):
- Notion 본문 — `format_chapter_outline()`. **신규 페이지 생성 시와
  `--rewrite-bodies` 때만** 반영 (Notion append 는 끝에만 붙는다)
- JSON (`sync_export_json_grouped`) — 책 dict 의 `"chapters"` 키
- Markdown (`sync_export_markdown`) — `<details>` 접이식 목차

`--no-chapter-outline` 으로 끈다.

---

## 테스트

```bash
pytest tests/
```

fixture: `examples/gongsandangseoneon - *.sdr/` 실제 KFX 예제 사용.

**이 환경에서는 플러그인 자동로드를 꺼야 한다** — conda 의 `anyio` pytest 플러그인이
설치된 pytest 와 버전이 안 맞아 collection 단계에서 `ModuleNotFoundError:
_pytest.scope` 로 죽는다. 프로젝트 코드 문제가 아니다:

```bash
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python -m pytest tests/ -q -p no:warnings
```

| 파일 | 대상 |
|---|---|
| `test_yjr.py` | YJR TLV 파싱 |
| `test_my_clippings.py` | My Clippings.txt 파싱 |
| `test_title_cache.py` | 제목 캐시 무효화 |
| `test_chapters.py` | `fill_clipping_chapters` breadcrumb 매핑 |
| `test_chapter_ranges.py` | `build_chapter_ranges` 페이지·Location 범위 |
| `test_notion_sync.py` | fingerprint 저장·dedup·카운트, `_split_chunks`, 재시도 |

`test_notion_sync.py` 는 네트워크를 타지 않는다 — Notion 호출부를 monkeypatch 한다.

---

## 알려진 미해결 이슈

우선순위 순. 손대기 전에 `DEVLOG.md` 6~8절을 함께 볼 것.

1. **교차 소스 dedup 미작동** — 위 "fingerprint 좌표계" 참조. 안정적인
   `book_id`(ASIN 우선, 정규화된 `제목+저자` 폴백)가 선결 과제.
2. **`Highlights` 카운트 고착** — 증분 sync 에서 갱신하지 않으므로(덮어쓰기
   방지) 값이 오래된 채 남는다. 기존 값을 읽어 더하는 방식이 필요.
3. **`My Clippings` 날짜 미정규화** — 파서가 로캘 문자열
   (`"Monday, January 1, 2024 10:00:00 AM"`)을 그대로 담는다. `models.Clipping`
   주석은 `"YYYY-MM-DD HH:MM:SS"` 라고 돼 있어 서로 안 맞는다. 그 결과
   `Last Highlighted` 가 이 소스에서는 절대 채워지지 않고,
   `max(added_date)` 도 사전순 비교라 무의미하다. 파서에서 정규화가 정답.
4. **`_META_RE` 가 영문 로캘 전용** — 한글 킨들의 "페이지/위치" 표기 미지원.
5. **LZPC 페이지네이션 캐시 미해독** — `DEVLOG.md` 5절.

---

## 실험적 기능

**챕터 목차** (`--no-chapter-outline` 으로 끔). 없어도 나머지는 그대로 동작한다.
제거할 경우 볼 구성 요소 목록은 README "챕터 목차" 절에 있다.
개별 클리핑에 챕터명을 붙이는 `fill_clipping_chapters()` 는 이 기능과 **별개로**
원래 있던 것이라 함께 지우면 안 된다.

---

## 의존성

`pip install -r requirements.txt` — 런타임/테스트 의존성 모두 포함.

- `python-dotenv` — `.env` 로드. 진입점 6개(`sync_kfx`, `tui`, `gui`,
  `sync_clippings_to_notion`, `notion_create_db`, `notion_refresh_covers`)가
  import 직후 `load_dotenv()` 호출. `NOTION_TOKEN`·`NOTION_DB` 를 여기서 읽는다.
  우선순위: CLI 인자 > 셸 환경변수 > `.env`. 템플릿은 `.env.example`.
- `PyQt6` — 맥 GUI 앱(`gui.py`). GPL 라이선스 — 배포할 계획이 생기면 확인할 것.
  미설치여도 CLI·TUI 는 그대로 동작하고 `gui.py` 진입점만 실패한다.
- `tqdm` — 진행 표시
- `requests` — Notion REST API 호출 + 표지 이미지 조회.
  Notion 클라이언트는 `kindle/notion_export.py` 의 `_NotionAPI` (429/5xx 백오프 재시도).
  **`notional` 은 제거됨** — pydantic v1 (`pydantic.main.ModelMetaclass`) 에 고정돼
  pydantic 2 환경에서 import 자체가 실패했다. 다시 추가하지 말 것.
- `pypdf` — kfxlib이 일부 KFX 변형에서 요구. 없으면 `extract_kfx_info failed: No module named 'pypdf'` 경고와 함께 본문·KL 맵이 비게 됨.
- Calibre + KFX Input 플러그인 — KFX 텍스트 추출 (선택, pip 외 별도 설치)

---

## 자매 프로젝트 — 종이책 클리핑 통합

`~/prj/highlight-capture` (**줄줄이**, React Native) — 종이책을 카메라로 찍어 OCR로
하이라이트를 뽑아 Notion에 저장하는 앱. 이 프로젝트와 **하나의 Notion DB로 통합하는 계획**이
진행 중이다.

→ 설계 문서: `~/prj/highlight-capture/CLIPPING_INTEGRATION_PLAN.md`
  (브랜치 `docs/clipping-integration-plan`. 다른 저장소에 있으니 통합 작업 전에 반드시 읽을 것)

### 통합 시 이 저장소가 받는 변경 (미착수)

| 현재 | 통합 후 |
|---|---|
| `fingerprint()` = SHA-1(`title\|type\|location_start\|location_end`) | **`clip_key`** — 본문 20자 이상이면 **내용만** 해시, 미만이면 Location 혼합 |
| Notion DB 5속성 (Title/Author/Highlights/Last Highlighted/Last Synced) | `Book Key`·`Sources`·`Devices`·ISBN/ASIN·Publisher 등 추가 |
| 클리핑 = `paragraph` 1개 (본문 + `* 메타` 한 덩어리) | `divider` → 회색 `paragraph`(메타) → `quote`(본문) — 줄줄이 포맷으로 통일 |
| 목차 = `format_chapter_outline()` 텍스트 블록 | 사람용 텍스트 + `code(json)` `clippings_toc` 병기 |
| `APNXInfo.asin` / `page_count` 미활용 | Book 메타로 반영 (ASIN은 종이책 ISBN과 잇는 별칭 키) |
| KSDK 파서(`kindle/ksdk.py`)의 `book_id`(ASIN-contentType-guid) 미노출 | `Devices` 속성 재료 — 파서가 이미 읽고 있으니 필드만 늘리면 됨 |

### `source_file` strip 해제 완료 — 그래도 삭제 탐지는 여전히 금지

(2026-09-20) `kindle/exporters.py` 의 `sync_export_json_grouped()` 가
`strip = ("book_title", "author", "source_file")` 로 **`source_file` 까지 제거**
하고 있었다. `book_title`·`author` 는 책 단위로 이미 있어 반복을 없앤 것이지만,
`source_file` 을 같이 지우면 내보낸 JSON에 **기기를 식별할 근거가 전혀 없어졌다.**
`strip` 에서 `source_file` 을 뺐다 — 이제 각 클리핑에 YJR 사이드카 경로 또는
KSDK DB 경로가 그대로 남는다.

🔴 **이것은 삭제 탐지의 선결 조건일 뿐 허가가 아니다. 삭제 탐지는 여전히 금지다:**
- KSDK 에도 **클리핑별** 기기 정보가 없다 (`device_name` 은 `last_read` 전용,
  하이라이트·북마크·노트에는 0건 — 위 "흔한 오해" 참조)
- "YJR 현재 상태"라는 개념이 2026-08-25 이후 무의미해졌다 (KSDK 저장소 이전)
- **기기 식별자를 반입 시점에 주입하는 설계 자체가 미해결**이다
  (`~/prj/reading_manager/DATA_MODEL.md` §9.1). `source_file` 원시 경로를
  그대로 `Devices` 속성에 쓸 수는 없다 — 마운트 경로·계정 폴더명이 기기별로
  들쭉날쭉해 정규화가 필요하다.

→ 다음 단계(주입 설계)는 이 저장소가 독단으로 정하지 않는다. `reading_manager`
  총괄에게 안을 올린 뒤 진행한다.

### My Clippings.txt 는 현재 상태가 아니라 편집 이력 로그다

킨들은 이 파일에 **append만 한다.** 하이라이트를 수정·삭제해도 이전 엔트리가 그대로 남는다.
실측 (8,421 엔트리 / 106권):

```
완전 동일 중복          237건
Location 구간 겹침    1,032쌍  (시작 Loc 동일 464 → 그중 내용 포함관계 336)
클리핑 한도 절단        988건 (11.7%)
```

실제 사례 — 하이라이트 핸들을 끌 때마다 초 단위로 쌓인다:

```
[남아 있는 나날] Loc452-453   7:43:40 (75자) → 7:43:53 (78자) → 7:44:00 (75자)
```

**최종본이 항상 더 길지 않다** (75→78→**75**). 따라서 승계 판정의 승자는 "가장 긴 것"이
아니라 **`added_date` 가 가장 늦은 것**이다. 사용자가 마지막에 남긴 의도가 정답.

권위 순서: **KFX+YJR(현재 상태) > My Clippings 최신 > 이전 버전(`superseded_by` 표시)**.
승계로 밀려난 항목도 **삭제하지 않는다** — 판정이 휴리스틱이라 되돌릴 수 있어야 한다.

한도 절단 988건은 `recover_clippings.py` 복구를 **ingest 선행 단계로 강제**한다.
복구 전에 키를 만들면 같은 하이라이트가 절단본/복구본 두 개로 갈린다.

### ⚠️ 클리핑 데이터를 분석할 때의 함정

**짧은 클리핑이 대량이다** — 기기별로 전체의 12~25%가 2자 이하다
(기기A 480/1,951 = 24.6%, 기기B 656/5,638 = 11.6%). "그", "L" 같은 오터치.

내용 해시로 중복을 판정하면 이들이 전부 한 덩어리로 뭉개져 **잘못된 결론이 나온다.**
실제로 통합 계획 1판이 이 함정 때문에 *"기기 간 Location이 다르다"* 고 오판했다 —
근거로 든 3건이 전부 1글자 클리핑의 우연한 충돌이었다.

→ 클리핑을 비교·집계할 때는 **정규화 후 20자 이상만** 대상으로 삼고, 표본 수를 함께 확인할 것.

### 좌표에 대한 현재 이해

- **Location** — 책 파일 구조에서 파생. 같은 판본이면 기기 무관 안정적. 킨들 내부 중복 제거의 1차 좌표
- **page** — KFX 플러그인/APNX가 만든 **추정값**. 2차 신호로만 사용
- **종이책과는 공통 좌표가 없다.** 인쇄 페이지 ≠ 킨들 추정 페이지(판본이 다름).
  종이책↔킨들 연결은 좌표가 아니라 **본문 내용**으로 한다

미확증: 기기 간 좌표 일치 여부. 두 기기가 서로 다른 책·구간을 읽어 **의미 있는 중복이 0개**라
데이터로 검증할 수 없었다. 간접 증거(공통 8권의 loc/page 비율이 대부분 5~10% 이내 일치)는
일관성을 지지한다. 통합 Phase 1에 직접 실험(같은 책 같은 문장을 두 기기에서 하이라이트 →
좌표 비교)이 잡혀 있다.

---

## 에이전트 통신 규약 (토큰 절약 모드) — 필수

여러 세션이 함께 일할 때 적용합니다. 정본: `~/prj/reading_manager/COMMS.md`

1. **금지** — 코드, 수정 내역(diff), 에러 로그를 대화창에 직접 출력하지 않습니다.
2. **저장** — 작업 결과와 긴 설명은 반드시 로컬 파일로 남깁니다 (소스코드 또는 `*.md`).
3. **통신** — 보고·지시는 **[파일 경로] + [1~2줄 요약]**만 보냅니다.
   예) `KSDK 파서 조사 완료. 결과는 kindle/KSDK_SURVEY.md 참조.`

에이전트 간 메시지, 사용자 대면 보고, 커밋 메시지 모두 해당합니다. 근거·수치·표는 파일에 두고 메시지에는 **어디를 보라**만 적습니다.

예외: 한 줄 사실 확인, 즉시 판단이 필요한 경고, 선택지만 나열하는 결정 요청.

**커밋 주체 구분** — 여러 세션이 같은 저장소에 커밋하면 author 가 동일해 git 로그로 구분되지 않습니다. 커밋 메시지 trailer 에 세션명을 남깁니다: `Session: <세션명>`

**언어** — 사용자 대면 텍스트는 한국어 존댓말로 통일합니다 (답변·보고·질문·커밋 메시지·문서). **에이전트 간 메시지(SendMessage)는 영어로 씁니다** — 토큰 절약 (2026-09-23 사용자 결정, 정본 `COMMS.md`).
