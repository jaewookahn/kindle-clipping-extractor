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

## 판단을 기다리는 것

1. **전량 반입 여부** — 사용자 결정. 34권·약 3천 건이면 Notion 요청이 약 3천 회라
   **20~30분**이 걸립니다 (3 req/s 제한)
2. **KFX 확보** — 본문은 KFX 또는 본문 캐시(71권)가 있어야 채워집니다. 지금 로컬에
   KFX 사본이 1권뿐이라, 전량 반입은 **기기 연결(MacDroid 마운트) 또는 WiFi 로 KFX 수신**이
   필요합니다. 본문이 없는 책은 가드가 통째로 건너뜁니다
3. **`Extract Source`·`Extracted At` 을 비웠습니다** — 파일로 넘겨받은 DB 는 언제 뽑은
   사본인지 알 수 없습니다. `--wifi` 로 방금 받은 경우에만 `Extracted At` 을 채웁니다.
   추측으로 채우면 삭제 판정 근거가 오염되므로 비워 두었습니다
4. **책 서지는 킨들 원문입니다** — 알라딘 조회는 아직 없습니다. 새 책은 킨들 제목·저자를
   `Title`·`Kindle Title` 양쪽에 넣고 `Needs Book Review` 를 세웁니다 (§8.2)
5. **`book_key` 는 `t:` 갈래** — KSDK `asin` 은 진짜 ASIN 이 아니라 넣지 않습니다 (§8.3).
   저자 토큰 정렬(§8.3 1순위)은 사용자 보류 상태 그대로입니다
