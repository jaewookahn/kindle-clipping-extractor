"""본문 캐시가 있는 14권을 KFX 실물 없이 Clippings DB 에 반입한다.

배경: 총괄 지시로 34권 중 `~/.kindle_kfx_text/` 캐시가 있는 14권(1,588건)만
반입하기로 함. process_book()은 documents/ 에서 실제 .kfx 파일을 스캔해야
동작하는데, 지금 기기는 연결돼 있지 않고(텔넷 관찰 중) MacDroid 마운트는
"stat 은 성공, content read 는 60초 타임아웃"인 낡은 캐시 상태라
(CLAUDE.md "MacDroid 마운트 함정" 그대로 재현 확인) 실물 KFX 를 못 읽는다.

**대신 text_cache 에 title·text·page_map·kl_offsets·toc 가 전부 저장돼 있어
KFX 파일 없이도 process_book 과 동일한 순서(추출 → fill_text → fill_pages →
fill_chapters → KL 변환)를 그대로 밟을 수 있다.** author 는 text_cache 에
없어 title_cache 의 제목 일치로 최선 조회한다(13/14 매칭, 1권은 빈 문자열).

기기 접속·WiFi 수신 없음. 로컬 파일만 읽는다.

⚠️ **2026-09-23 흡수 완료 — 이 스크립트는 기록용으로만 남긴다, 재사용 금지.**
같은 아이디어(파일명→ASIN 매핑으로 KFX 안 열고 진행)를 `kindle/text_cache.py`
의 `index_by_source_name()` + `sync_kfx.py` `process_book()` 에 흡수했다.
이제는 그냥 `sync_kfx.py --kindle <documents> --ksdk-db <db> --clippings-db
<ID> --books-db <ID>` 를 돌리면 본문 캐시가 있는 책은 자동으로 이 경로를
탄다. 같은 14권을 정식 경로로 재실행해 "생성 0 / 갱신 1,588" 로 이 스크립트
결과와 동일함을 확인했다(CLIPPINGS_DB_TRIAL.md).
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, "/Users/codex/prj/kindle-clipping-extractor")
from kindle import text_cache
from kindle.ksdk import parse_ksdk_db
from kindle.ebook import (fill_clipping_text, fill_clipping_pages,
                          fill_clipping_chapters, fill_clipping_kindle_locations,
                          build_chapter_ranges)
from kindle.clippings_db import upsert_clippings

DB_PATH = Path("/private/tmp/claude-501/-Users-codex-prj-kindle-clipping-extractor"
               "/0944b9b9-571b-4982-b0d4-66eaf951e887/scratchpad/wifi_pulled_ksdk.db")
TITLE_CACHE = Path.home() / ".kindle_kfx_titles.json"
OUT = Path(__file__).parent / "cached_ingest_result.json"

TARGET_ASINS = [
    "Q0M79E91I2ON20724UQ70LIHOI3UWDXV", "W48DPCW9ADHS48KRFPLEY7215EJYUXYA",
    "YT67I7DH0KM3DB5DCP4DJ189TRV728ML", "AEWT9OBK554KIZD0SDWU7WG3RBJQL2MW",
    "B57V46SUCZ69ZXKQNRUTJMOD1Q6XWB4F", "D8NUFF6GCGSR178G1XGD5A0B0OTY3U70",
    "LSRE10EQJQ4251RYQNXMHEBETHANFX5M", "07K2YWUO7JOJASORUUJWR718N2W95BFF",
    "9CLMRW8A3V1SPQ2NIPMOYETC7BJ9PCMO", "NA3O15O15DH55LBA7PU3RPJZQIEEZ22A",
    "ZAMTKDA1NRE77OCQC6NC21RCH4GW4XZC", "K8SKBVN4GHDP9FJYUV3TWL023BZRDCF8",
    "MJLCVO19RTLASSC2X14L31UUDPZ6NE29", "4FVBXAFUM2A454Y4BHK3SAOGGBNJIH0A",
]


def find_author(title: str, title_cache: dict) -> str:
    for e in title_cache.get("books", {}).values():
        if e.get("title") == title and e.get("author"):
            return e["author"]
    return ""


def main() -> None:
    title_cache = json.loads(TITLE_CACHE.read_text())
    all_clips = parse_ksdk_db(DB_PATH)   # book_title == ASIN (아직 제목 안 채움)
    by_asin: dict = {}
    for c in all_clips:
        by_asin.setdefault(c.book_title, []).append(c)

    skipped_no_cache = sorted(set(by_asin) - set(TARGET_ASINS))
    processed, all_new = [], []

    for asin in TARGET_ASINS:
        entry = text_cache.load(text_cache.cache_key(asin=asin))
        if entry is None:
            skipped_no_cache.append(asin)   # 목표에 있었는데 캐시 로드 실패 — 방어적
            continue
        clips = by_asin.get(asin, [])
        title = entry["title"]
        author = find_author(title, title_cache)
        for c in clips:
            c.book_title, c.author = title, author

        book_text = entry["text"]
        page_map = entry.get("page_map")
        kl_offsets = entry.get("kl_offsets")
        toc = entry.get("toc")

        fill_clipping_text(clips, book_text)
        if page_map:
            fill_clipping_pages(clips, page_map)
        if toc:
            fill_clipping_chapters(clips, toc)
        for c in clips:
            c.char_start = c.location_start
        if kl_offsets:
            fill_clipping_kindle_locations(clips, kl_offsets)
            for c in clips:
                c.kl_converted = c.location_start is not None
        else:
            print(f"  [경고] {title}: KL 맵 없음 — 좌표 미변환, 키 없이 건너뜀")

        processed.append({"asin": asin, "title": title, "author": author,
                          "clips": len(clips)})
        all_new.extend(clips)
        print(f"  {title[:30]:<32} {author[:15]:<16} {len(clips)}건")

    print(f"\n총 {len(processed)}권 / {len(all_new)}건 → Clippings DB upsert 시작")
    res = upsert_clippings(
        all_new, token=__import__("os").environ["NOTION_TOKEN"],
        clippings_db="3e477e83-8d92-81d5-89fe-fbad0b325197",
        books_db="3e477e83-8d92-8140-ae2f-d7128bf1f537",
        primary_source="kindle-ksdk", extracted_at=None,
    )
    result = {
        "processed_books": processed,
        "skipped_no_text_cache": skipped_no_cache,
        "created": res.created, "updated": res.updated,
        "keyless": res.keyless, "excluded": res.excluded,
        "errors": res.errors,
    }
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"\n생성 {res.created} / 갱신 {res.updated} / 키없음 {res.keyless} / "
          f"제외 {res.excluded} / 오류 {len(res.errors)}")
    print(f"건너뛴 책(본문캐시 없음) {len(skipped_no_cache)}권: {skipped_no_cache}")
    print(f"결과 파일: {OUT}")


if __name__ == "__main__":
    main()
