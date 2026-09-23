# Clippings DB 쓰기 전환 — 시험 반입 결과 (2026-09-22)

스키마·ID: `~/prj/reading_manager/docs/NOTION_SCHEMA.md` · 규칙: `DATA_MODEL.md` §4·§6·§7

## 한 것

`sync_kfx.py --clippings-db <ID> --books-db <ID>` 모드를 추가했습니다
(`kindle/clippings_db.py`). 클리핑마다 `kindle/keys.py` 로 `clip_key` 를 계산하고,
책마다 `Book Key` 로 기존 row 를 한 번에 읽어 **있으면 PATCH, 없으면 POST** 합니다.

- 반입 순서 §6.1 그대로 — `process_book` 의 본문 가드(§6.1.1) 통과분만, POST-KL 변환
  뒤에 키를 만듭니다. 이 모드에서 `--allow-empty-text` 는 **거부**합니다
- KL 맵이 없어 좌표가 raw offset 으로 남은 클리핑은 **키를 만들지 않고 쓰지 않습니다**
  (키 없는 row 는 upsert 불가 → 재실행마다 중복). 건수만 보고합니다
- 옛 경로(책 페이지 본문 쓰기·`~/.kindle_kfx_sync.json`·`~/.kindle_notion_sync.json`)는
  이 모드에서 **건드리지 않습니다**. 롤링 백업(`-o` 산출물 등)은 그대로입니다
- `Device` 비움(§9.1). 사용자 입력 속성(Tags·Note·Paraphrase·Superseded By·Attached To)은
  쓰지 않습니다 — 갱신 때 덮지 않습니다

## 시험 반입 — 1권

| 항목 | 값 |
|---|---|
| 책 | 먼저 온 미래 (로컬 KFX 사본 `~/kindle_annotation_backup/kfx-from-device/`) |
| 어노테이션 | KSDK DB — 09-21 WiFi 로 받은 사본 (3,686,400B) |
| 기기 접속 | **없음** (telnetd 관찰 중) |
| 1차 실행 | 생성 **250** / 갱신 0 / 키 없음 0 / 오류 0 (약 2분) |
| 2차 실행 (멱등성) | 생성 **0** / 갱신 250 — 중복 없음 |
| Notion 확인 | row 250, 고유 Clip Key 250, Book relation 250/250, Chapter 250/250 |
| 구성 | highlight 215 · bookmark 27 · note 8 / Color yellow 215 |
| Books DB | "먼저 온 미래" 1 row 생성, `Book Key=t:8ada8f4c2f69d2ce`, `Needs Book Review` ✓ |

- Clippings DB: https://app.notion.com/p/3e477e838d9281d589fefbad0b325197
- 책 페이지: https://app.notion.com/p/3e477e838d9281ce8a84e9cb8e5579b0

## 시험 중 발견해 고친 것

**북마크에 한 글자 본문이 들어가 키가 갈릴 뻔했습니다.** 기존 `fill_clipping_text` 는
북마크에도 좌표 위치의 한 글자(예: `"에"`)를 잘라 넣습니다. 그대로 키를 만들면
`sha1(bk|bookmark|420|"에")` 가 되어, 본문이 없는 My Clippings 북마크
(`…|420|""`)와 **같은 북마크가 두 row 로 갈립니다.** 쓰기 쪽에서 북마크 본문을 비우도록
고쳤습니다 (옛 경로 동작은 그대로). 테스트 추가.

## 표지 연동 추가 (2026-09-22)

`_book_page`(신규·기존 모두)가 이제 표지를 확인합니다 — `kindle/covers.py`의
`hi_res()` + `notion_export._get_cover_url`(알라딘→Yes24→Google Books) 재사용.

- **이미 표지가 있으면 손대지 않습니다** (`page.cover` 를 먼저 확인) — 사용자가
  손으로 바꾼 표지를 보존
- KFX 내장 표지는 로컬 파일이라 쓰지 않습니다 — 외부 검색 결과만
- 못 찾으면 비웁니다 — placeholder(`NO_COVER_IMG`)를 넣지 않습니다(나중에
  진짜 표지로 채울 때 "이미 있음"으로 오판되는 것을 막기 위해)
- 알라딘 URL 은 `hi_res()` 로 cover200 → cover500 승격

『먼저 온 미래』에 적용해 확인: 표지 없음 → 알라딘 cover500 URL 로 채워짐
(`https://image.aladin.co.kr/product/36659/88/cover500/8962626608_1.jpg`) →
재실행해도 동일 URL 유지(덮어쓰지 않음).

## 본문 캐시 14권 반입 완료 (2026-09-22, 총괄 승인분)

**대상**: KSDK DB 의 34권 중 `~/.kindle_kfx_text/` 본문 캐시가 있는 14권만
(1,588건). 나머지 20권은 캐시가 없어 **가드가 정상적으로 건너뜁니다.**

**기기 접속 없음.** 실물 KFX 도 안 읽었습니다 — MacDroid 마운트를 먼저
시도했으나 `stat` 은 성공해도 실제 읽기가 60초 타임아웃(문서화된 "MacDroid
마운트 함정" 그대로 재현)이라 **텍스트 캐시(`title`·`text`·`page_map`·
`kl_offsets`·`toc` 전부 보관)만으로** `process_book` 과 동일한 순서
(fill_text→fill_pages→fill_chapters→KL 변환)를 밟는 일회성 스크립트로
처리했습니다 — `tools/migrations/2026-09-22_ingest_cached_14books.py`.
author 는 텍스트 캐시에 없어 제목 캐시의 제목 일치로 최선 조회(13/14 성공,
"벨킨 이야기"만 빈 문자열).

| 항목 | 값 |
|---|---|
| 처리 | 14권 / 1,588건 (사전 로컬 검산과 정확히 일치) |
| 결과 | 생성 **1,338** / 갱신 **250**("먼저 온 미래" 재확인) / 키 없음 0 / 제외 0 / 오류 0 |
| Notion 확인 | Clippings row 1,588, 고유 Clip Key 1,588, `Needs Review` 23건 |
| Books DB | 14권 생성, 표지 10/14 (알라딘 검색 실패 4권: 성경전서·공산당선언·권력과 진보·Pompeii) |
| 결과 파일 | `tools/migrations/2026-09-22_ingest_cached_14books_result.json` |

### 건너뛴 20권 (다음 기기 연결 때 캐시 채우기 우선순위)

```
1GBDDX0GU10Y17AW7QMBIF7DFDNJGISK  2MTWRE32QMOIUGA8ABXJTX38ORCRAVXU
3N6LUN4ZZJ4RUR385D9QIXYHRPE5CJKA  75B03680B0ZUXVFAUQG8GNCDWLAS8MM5
89EH7J5BPV3HKJ6JE0AAVV5LS2UAKUN1  CWZAY7V6HXWNUBD3FA1RVJZZHLZPY409
GGZLXJPVASZDCRE4IFVH0IQSS15JRLPW  H73W9KZDAT8L00U15O7LGCPWGR3UK95X
H7OCTJGYSM3Y3YAVEY8O8LX5QGWH19IB  H99J2FXWFWFRQ22U12BJDF2DZAWDV3BG
HBITNZ9BQFWJB0JJPV8HR6FPCDJ8PG3L  LDBM08DP8BXJDO6JTSYZ9N3BFP95YB8J
MKRM49TEY0ROO2YGO8J0SALG55N1T9VC  MPYIRYJGJB3X9KGLZSA5QOCUQJUG0S7V
PV4V22T81EZNKIYZ4U1031VJ4QWWA6IX  TUG3EXP23M7518UVD18LR3EEX1NOGYGR
X5Z9PZ2K1VMHS682Y7SY8MYBPSJY9XG4  YSDAVN35WJ6SPKHXZ5V75TUKJMRI09KU
Z3KB8OU0UF8BEK7SC8DMLCBWWQTX1I4Y  ZY4X9G1E9VP2883IRBI6V1H170XYQ2BE
```
(ASIN 은 `.sdr` 폴더명이 아니라 KFX 메타데이터에만 있어, 제목을 알려면
기기 연결이나 MacDroid 정상 마운트 시 각각 메타데이터 추출이 필요합니다.)

## 아직 판단을 기다리는 것

1. **나머지 20권 반입 여부** — 본문 캐시부터 채워야 합니다(기기 연결 또는
   WiFi KFX 수신 필요) — 지금은 접속 금지 상태라 보류
2. **`Extract Source`·`Extracted At` 을 비웠습니다** — 파일로 넘겨받은 DB 는 언제 뽑은
   사본인지 알 수 없습니다. `--wifi` 로 방금 받은 경우에만 `Extracted At` 을 채웁니다.
   추측으로 채우면 삭제 판정 근거가 오염되므로 비워 두었습니다
3. **책 서지는 킨들 원문입니다** — 알라딘 조회는 표지만 했고 서지 텍스트(출판사·
   ISBN 등)는 아직 없습니다. 전 책 `Title`·`Kindle Title` 양쪽에 킨들 원문을 넣고
   `Needs Book Review` 를 세웠습니다 (§8.2)
4. **`book_key` 는 `t:` 갈래** — KSDK `asin` 은 진짜 ASIN 이 아니라 넣지 않습니다 (§8.3).
   저자 토큰 정렬(§8.3 1순위)은 사용자 보류 상태 그대로입니다
5. **표지 4권 미확보** — 알라딘·Yes24·Google Books 전부 실패(성경전서·공산당선언·
   권력과 진보·Pompeii). 재시도하면 캐시 미스만 재조회되므로 비용은 낮습니다


## 파이프라인 흡수 + 양방향 relation + 실시간 뷰 + 렌더링 시안 (2026-09-23)

### 1) 일회성 스크립트 흡수 완료

`kindle/text_cache.index_by_source_name()` 로 (파일명→ASIN) 매핑을 한 번
만들어 `process_book()` 이 KFX 를 열기 *전에* 먼저 확인한다. 이미 본문까지
캐시된 책은 KFX 를 아예 안 열고 진행 — MacDroid 마운트가 `stat` 만 성공하고
실제 읽기는 막혀 있어도(실측 재현) 더 이상 멈추지 않는다(§0.4 캐시 설계
의도 그대로).

**같은 14권을 정식 `sync_kfx.py --clippings-db` 경로로 재실행해 검증**:
0바이트 placeholder KFX 로 만든 documents/ 를 대상으로 실행 →
`생성 0 / 갱신 1,588 / 키 없음 0 / 오류 0` — 일회성 스크립트와 완전히
동일한 결과. (경고 28개는 placeholder 파일 크기가 캐시 기록과 달라 재추출을
한 번 시도했다가 실패 후 캐시로 대체된 것 — 실제 마운트에선 크기가 같아
이 경고조차 없이 바로 캐시를 쓴다.) `tools/migrations/
2026-09-22_ingest_cached_14books.py` 는 기록용으로만 남기고 재사용 금지
주석을 달았다.

### 2) 양방향 relation

`Book`(Clippings→Books) 을 `single_property` → `dual_property` 로 전환,
Books 쪽 이름 `Clippings`. **전환 자체는 기존 1,588행의 역방향을 소급
채우지 않는다**(실측) — 클리어 후 재설정(진짜 상태 전이)이라야 Notion 이
다시 계산한다(실측). 1,588행 전부 이 방식으로 백필, 오류 0. `NOTION_SCHEMA.md`
갱신 필요(별도 커밋 예정).

### 3) 책 페이지 실시간 클리핑 뷰 — ① 질문 답: **가능함**

Notion API `2025-09-03` 의 `POST /v1/views` `create_database` 로 책 페이지
**안에 Clippings DB 를 그 책(Book relation)으로 거른 linked view** 를 심을
수 있다. 데이터는 한 벌 그대로다 — 사본이 아니라 필터링된 창. Location 오름차순
정렬도 붙였다. `kindle/clippings_db.py::ensure_clippings_view()` 로 구현,
`_book_page()` 가 책 페이지를 찾거나 만들 때마다 자동 확인(이미 있으면
다시 안 만듦). `--no-clippings-view` 로 끌 수 있다.

**실기기 확인**: 『먼저 온 미래』 책 페이지에 실제로 심어 확인함 —
https://app.notion.com/p/3e477e838d9281ce8a84e9cb8e5579b0
(다른 13권에는 아직 적용 안 함 — 아래 렌더링 시안 선택 후 함께 반영 예정)

### 4) 책 페이지 본문 렌더링 시안 3개 (실제 책 페이지 아닌 별도 시험 페이지)

『먼저 온 미래』 앞 40건(챕터 5개)으로 미리보기. 세 안 모두 페이지 맨 위
요약 한 줄 + 챕터별 구분을 공통으로 갖는다.

| 안 | 특징 | 링크 |
|---|---|---|
| A — 인용 + 옅은 메타 | `quote` 블록(본문) 아래 회색 이탤릭 메타 줄. 가장 담백함 | https://app.notion.com/p/3e477e838d9281d1bc42fdb0f4ed5738 |
| B — 색상 콜아웃 | `callout` 배경색을 킨들 하이라이트 색으로(🟡🔵💗🟢🟠), 메타는 콜아웃 안 둘째 줄 | https://app.notion.com/p/3e477e838d928140ab2dcc7694c60f67 |
| C — 챕터별 토글 | B 의 콜아웃을 챕터 단위 `toggle` 안에 접어 넣음 — 긴 책(523건) 스크롤 대응 | https://app.notion.com/p/3e477e838d9281b5a8fdc9f67901166d |

색 매핑: `COLOR_CENSUS.md` 실측 6색 중 `dark_blue`·`blue` 는 Notion 배경색이
하나(`blue_background`)뿐이라 아이콘(🔵/🔷)으로만 구분했다. 노트는 아직
시안에 안 넣었다 — 안이 정해지면 하이라이트 바로 아래 접은 토글(💭)로
붙일 계획.

**미결**: ①(실시간 뷰)이 이미 동작하므로, ②(본문 렌더링)는 "보기 좋게
꾸민 사본"이 될 수밖에 없다 — 정본은 항상 Clippings DB. 사용자가 rendering
자체를 원하는지(뷰만으로 충분한지) 먼저 확인이 필요할 수 있다.


## Linked-view "feed" bug — rebuilt, re-check pending (2026-09-23)

The first linked view (table, `create_database`) on the 먼저 온 미래 page
silently ended up as an internal `type: "feed"` (undocumented view type;
GET returns "Unsupported view type: feed") which renders titles large/bold —
matching the reported symptom. **The cause ("opened in the Notion app and
auto-converted") is an inference, not an observation** — the only hard
evidence is that `last_edited_by` on the view showed a human user id, not
this integration's. Deleting/patching that specific view via the API
consistently 404'd once it was in this state.

**Fix applied**: deleted the whole `child_database` block (not just the
view) and recreated it fresh via `create_database` with an explicit
`type: "table"` view only. Verified via `GET /v1/views?database_id=`: the
new block has **exactly one view, type=table**. New block id
`3e477e83-8d92-816d-a42e-c752bc7dea58`, view id
`3e477e83-8d92-8148-970d-000ce9f69adf`.

**Open question**: whether opening the page in the Notion app is what
flips it. Next step is to re-`GET` this view's type *after* the user has
opened the 먼저 온 미래 page, and report whether it changed.
