# 텍스트 캐시 채우기 — 중단 지점 (MTP 동시 사용 회피)

중단: 2026-09-21 00:2x · 세션 `킨들클리핑new` · 지시: 리딩총괄2 (스크립트
재배포·`sqlite3` 확인 작업과 MTP 를 동시에 쓰면 깨진다 — 우선순위 변경으로 중단)

## 진행 상황

```
~/.kindle_kfx_text/*.json.gz  71개  (SIGTERM 으로 안전 종료 — 부분 기록 없음,
                                     각 항목은 tmp→replace 원자적 저장이라
                                     중단 시점에 쓰던 파일도 깨지지 않는다)
```

`~/.kindle_kfx_titles.json` 도 함께 갱신됐다(`fill_text_cache.py` 가 매 책마다
`title_get_or_extract` 를 거치므로).

## 재개 방법

`fill_text_cache.py` — `/private/tmp/claude-501/-Users-codex-prj-kindle-clipping-extractor/0944b9b9-571b-4982-b0d4-66eaf951e887/scratchpad/fill_text_cache.py`
(세션 스크래치패드라 이 세션이 끝나면 사라진다 — 필요하면 재작성).

이미 캐시된 71권은 `TC.has(key)` 로 자동으로 건너뛴다. 처음부터 다시 돌려도
안전하고, 재개는 그냥 같은 스크립트를 다시 실행하면 된다 — 중단 지점을
따로 기록해 재시작 지점을 계산할 필요가 없다.

⚠️ **`kindle.device.mtp_direct_session()` 은 다른 MTP 세션과 동시에 열 수
없다** (`libusb_claim_interface() = -3`). 이번에 하려는 스크립트 재배포·
`;log mrpi` 실행·산출물 회수가 전부 MTP 를 쓰므로, 그 작업이 끝나기 전엔
캐시 채우기를 재개하지 않는다.

## 왜 멈췄나

우선순위가 바뀌었다 — 온디바이스 클리핑 추출이 실제로 되는지 지금 확인하는
것이 이번 차례의 목표가 됐다(사용자 지시, `Scribe 이후로 미룬다`는 판단은
철회됨). 그 작업이 스크립트 재배포·`;log mrpi` 실행을 필요로 해서 같은 MTP
채널을 놓고 캐시 채우기와 겹칠 수 있어 먼저 멈췄다.
