# 킨들 컬렉션을 맥에서 관리하기 — 조사 메모

작성일: 2026-12-14 · 대상: Kindle Colorsoft SE (FW 5.19.6) · 상태: **A안 실기기 검증 완료 — 생성·멤버 지정·삭제 모두 성공 (테스트 컬렉션은 삭제함)**

## 사용자 요구

킨들에서 컬렉션을 관리하는 게 번거롭다. 맥에서 하고 싶다.

## 실측 (읽기 전용, 2026-12-14)

- **저장 위치**: `/var/local/cc.db`
  - 컬렉션 자체는 `Entries`에 `p_type='Collection'`인 행이다(이름은 `p_titles_0_nominal`, id는 `p_uuid`).
  - 소속은 링크 테이블 `Collections(i_collection_uuid, i_member_uuid, i_order, i_member_cde_type, i_member_cde_key, i_member_is_present, i_is_sideloaded)`에 있다.
- **현황**: 컬렉션 13개
  - 목록: Nonfiction, Fiction, Bio, Tech, Temp samples, Reading, SciFi, Christianity, Literature, Nonfiction (local), [Reading], History, Papers
  - 소속 행 278개: 사이드로드 193 (PDOC 185 + EBOK 8), 클라우드 85 (그중 기기에 없는 것 48)
- **장서 구성**: USB 사이드로드 177권 (PDOC 166 + EBOK 11), 클라우드 다운로드 32권
- **클라우드 동기화 흔적**:
  - `Collections`에 INSERT/UPDATE/DELETE 트리거가 있다. 트리거는 `CatalogChanges`에 `COLLECTION_RELATION`을 기록한다(아마존 컬렉션 동기화용).
  - 설정값: `isAuditLogEnabled=1`, `areAuditLogTriggersSuppressed=0`, `migrationVersion=3`
  - 트리거가 쓰는 `get_collection_relation_external_id()`는 카탈로그 프로세스 안에만 있는 사용자 정의 SQL 함수로 보인다. 그렇다면 외부 `sqlite3`로 쓰면 트리거에서 실패한다(추정, 미시험).
- **카탈로그 서비스**: `127.0.0.1:9101` LISTEN.
  - `GET / /query /change` 모두 `401 {"Error": "Unauthorized request."}`
  - 이 펌웨어에서는 인증이 필요하다. 인증 방식은 아직 모른다.

## 선택지

| 안 | 내용 | 장점 | 위험·비용 |
|---|---|---|---|
| A. 카탈로그 API(9101) | 기기 프레임워크가 9101을 부를 때 쓰는 인증 방식을 찾아 같은 방식으로 요청 | 홈 화면에 즉시 반영, 클라우드 동기화와 일관 | 인증 방식 조사가 필요(프레임워크 파일 분석). 못 찾을 수 있다 |
| B. DB 직접 수정 + UI 재시작 | `cc.db` 백업 → 프레임워크 정지 → 트리거 억제 상태로 수정 → 재시작 | 확실히 바꿀 수 있다 | 적용할 때마다 화면 재시작(수십 초). 잘못하면 DB가 불일치(백업으로 복구). 클라우드 항목은 이후 동기화로 되돌려질 수 있다 |
| C. 아마존 Kindle 앱(맥) | 클라우드 컬렉션 동기화 활용 | 개발이 필요 없다 | 클라우드 책에만 적용된다 — 소속의 70%를 차지하는 사이드로드 책은 안 됨 |

권장: **A를 먼저 읽기 전용으로 조사**하고(기기 프레임워크에서 9101 호출부·인증 헤더 탐색), 안 되면 B를 백업과 함께 진행한다.

## 맥 쪽 화면(미정)

- **(1) Calibre 태그 연동**: Calibre에 있는 책만 다룰 수 있다.
- **(2) 맥 앱 탭**: 기존 `gui.py`는 USB 시절 도구라 갱신이 필요하다(사용자도 업데이트 의향).
- **(3) 텍스트 파일**: 가장 단순하다.

→ 기술 경로(A/B)가 정해진 뒤 결정한다.

## A안 조사 결과 (2026-12-14, 읽기 전용)

- **서버/클라이언트 구현**: `/usr/lib/libccat.so`. `Unauthorized request.`, `AuthToken`, `run_ccat:auth_setup:Token = %s` 문자열이 들어 있다.
  - 9101을 부르는 쪽: `KPPMainApp`, `kfxreader`, `libscanner`, `libarchive`, `libextractor_util` 등
- **헤더 형식**: `AuthToken: <토큰>` (`libarchive.so`의 `AuthToken: %s`)
- **토큰 출처**: `liblab126utils.so`의 `get_lab126_session_token()` → **`/tmp/session_token`**
  - 44바이트, 부팅마다 다시 만들어지는 것으로 보인다.
  - 오류 문구: `Token file seems to be empty!`, `Unable to read token file`
  - (`/var/local/token`은 계정 프로필 폴더라 무관하다)
- **확인**: 토큰을 붙인 `POST http://127.0.0.1:9101/query`가 `{"type":"QueryResponse","values":[…Collection…]}`로 응답했다.
  - 필터 `{"Equals":{"value":"Collection","path":"type"}}`
  - 토큰 없이 보내면 401이다.
  - `GET /`는 `{"Error":"missing function process_/"}` → 경로가 곧 함수 이름이다(`/query`, `/change` 등).
- **결론**: A안이 가능하다. 기기 안에서(127.0.0.1) 토큰을 읽어 요청하면 된다. 맥에서 직접 9101로는 못 간다(루프백 전용) → 기기 쪽 스크립트가 적용한다.

## 쓰기 검증 결과 (2026-12-14, 사용자 승인)

`tools/kindle_collections/ccat_api.py`(텔넷 경유, 토큰은 기기 안에서만 읽음)와 `write_test.py`로 확인했습니다.

| 동작 | 명령 (`POST /change`, `{"commands":[…],"type":"ChangeRequest","id":n}`) | 응답 | 확인 |
|---|---|---|---|
| 생성 | `{"insert":{"type":"Collection","uuid":U,"lastAccess":t,"titles":[{"display":이름}],"isVisibleInHome":true,"isArchived":false,"collections":null}}` | 성공 | `Entries`에 Collection 행 생성, 홈 컬렉션 목록에 표시(사용자 확인) |
| 멤버 지정 | `{"update":{"type":"Collection","uuid":U,"members":[책 Entry uuid…]}}` | `{"ok":true,"changes":1}` | `Collections` 링크 생성, 컬렉션 안에 책 표시(사용자 확인) |
| 삭제 | `{"delete":{"uuid":U}}` | `{"ok":true,"changes":1}` | 컬렉션만 삭제되고 책은 그대로(13개로 복귀) |

- `members`는 **전체 목록으로 교체**하는 방식으로 보인다(추가·제거는 목록을 계산해서 보냄 — 다음 단계에서 확인).
- 첫 시도 때 응답 파싱 버그로 응답을 못 읽었지만, 생성은 이미 실행된 상태였다. 그래서 재시도하지 않고 상태를 확인한 뒤 이어서 진행했다. 중복 생성을 막으려고 매번 DB로 확인한다.

## 다음 단계 (미착수)

1. ~~쓰기 형식 검증~~ — 완료(위 표)
2. 맥 쪽 편집 방식 결정(텍스트 파일 / 앱 탭 / Calibre)과 전달 경로 결정(문서 트리거·Calibre 연결 시·텔넷).

## 삭제 문제 조사 결과 (2026-12-14, 임시 문서로 재현)

- **종류 없는 삭제 `{"delete":{"uuid":C}}`**: `ok`·`changes:1`을 돌려주지만 **아무것도 지우지 않는다**.
- **책이 든 컬렉션에 종류 지정 삭제 `{"delete":{"type":"Collection","uuid":C}}`**: 역시 조용히 무시된다.
- **`update members []` → 종류 지정 삭제**: 컬렉션이 즉시 지워지고 **소속 책 항목은 남는다**. → 앱의 삭제 절차로 채택했다(`collection_plan.to_commands`).
- **이름 변경 `update … titles`**: 검증됐다.
- 첫 시험에서 `calibre-connect.mobi` 항목이 사라진 일은 재현되지 않았다. 고친 파서로 시험한 세 방식 모두 책 항목이 유지됐다.
  - 당시에는 SQL 파서 버그와 DB 잠김 오류 줄(`database is locked`)을 결과로 오인하는 문제가 겹쳐 확인이 부정확했다.
  - **조치:** `reScanFile`로 다시 색인해 복구했다(책 키가 같아 표지 썸네일도 유지된다).
  - **안전망:** 앱 적용(`device_link.apply_plan`)이 적용 전후 책 항목을 비교한다. 파일은 있는데 항목이 사라지면 자동으로 다시 색인하고 결과 창에 알린다.
- **DB 잠김**: 킨들이 색인 중이면 `cc.db` 읽기가 `database is locked`로 실패한다. `Catalog.sql`은 `-cmd '.timeout 8000'` + 재시도로 처리하고, 오류 줄을 결과 행으로 쓰지 않는다.

## 앱 적용 흐름 실기기 검증 (2026-12-14)

임시 문서 2개로 `device_link.apply_plan`을 그대로 돌렸다.
- 생성(+책 1권) → 책 교체 → 이름 변경 → 삭제, 모든 단계가 `status=done`, 대조 이슈 0
- 기존 컬렉션 13개는 변경이 없고, 임시 문서 항목도 유지됐다
- 적용마다 `~/kindle_annotation_backup/collections/collections-*.json` 백업이 만들어졌다
