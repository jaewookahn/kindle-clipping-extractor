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
