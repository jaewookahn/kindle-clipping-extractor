"""Clippings DB 쓰기 — 클리핑 하나를 Notion row 하나로 upsert 한다.

스키마·규칙 정본: `~/prj/reading_manager/DATA_MODEL.md` §4·§5·§6·§7,
실제 DB ID·속성: `~/prj/reading_manager/docs/NOTION_SCHEMA.md`.

## 무엇을 하나

책마다 `Book Key` 로 이미 있는 row 들을 한 번에 읽어 `Clip Key → page_id` 를
만든 뒤, 클리핑마다 있으면 PATCH, 없으면 POST 한다. 재실행해도 같은 키는 같은
row 로 가므로 멱등하다 — 옛 경로처럼 로컬 fingerprint 상태 파일에 기대지 않는다.

## 쓰지 않는 것

- `Device` — 기기 식별 주입 설계(§9.1)가 미결이라 비운다
- 사용자 입력 속성(`Tags`·`Note`·`Paraphrase`·`Superseded By`·`Attached To`) —
  갱신 때 건드리지 않는다 (§4 "항상 보존")
- `Extract Source` — `device`/`cache` 를 가를 근거(DB 가 기기에서 막 온 것인지
  예전 사본인지)를 이 경로가 모른다. 추측해서 채우면 삭제 판정 근거가 오염되므로
  비운다

## 키를 만들 수 없는 클리핑

Location(POST-KL) 이 없는 킨들 클리핑은 §7 에 따라 키를 만들지 않는다. 키 없는
row 는 upsert 할 방법이 없어 재실행마다 중복되므로 **쓰지 않고 건수만 보고**한다.
원본(KSDK DB·YJR)은 그대로 남아 있어 잃는 것은 없다.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Optional

from kindle.covers import hi_res
from kindle.keys import book_key, compute_clip_key, normalize_content, strip_color_tag
from kindle.models import Clipping
from kindle.notion_export import _NotionAPI, _clean_id, _fail, _get_cover_url, _split_chunks

_COLOR_TAG = re.compile(r"^\[([A-Za-z][A-Za-z_]*)\]\s?")
_WRITE_TYPES = ("highlight", "note", "bookmark")   # last_position 은 제외 (§6.4)

# Views API(선형 뷰 임베드)는 2025-09-03 이상이 필요하다 — 나머지 쓰기는
# 기존 2022-06-28 그대로 두고 이 기능만 별도 버전으로 호출한다(총괄 지시,
# 2026-09-23: 책 페이지를 열면 클리핑이 바로 보이게, 자동으로).
_VIEWS_API_VERSION = "2025-09-03"


@dataclass
class Row:
    clip: Clipping
    clip_key: Optional[str]
    properties: dict


@dataclass
class UpsertResult:
    created: int = 0
    updated: int = 0
    keyless: int = 0            # Location 없음 → 키 없음 → 안 씀
    excluded: int = 0           # last_position 등
    errors: list = field(default_factory=list)


def _rt(text: str) -> list:
    return [{"type": "text", "text": {"content": chunk}} for chunk in _split_chunks(text)] if text else []


def _iso(added: Optional[str]) -> Optional[str]:
    if not added:
        return None
    try:
        return datetime.strptime(added, "%Y-%m-%d %H:%M:%S").isoformat()
    except ValueError:
        return None


def build_row(c: Clipping, *, bk: str, primary_source: str,
              book_page_id: Optional[str], extracted_at: Optional[str]) -> Optional[Row]:
    """Clipping → (clip_key, properties). last_position 등 반입 대상이 아니면 None."""
    if c.clip_type not in _WRITE_TYPES:
        return None

    # 북마크는 본문이 없다 (§6.4·§7). fill_clipping_text 가 북마크에도 좌표 위치의
    # 한 글자를 잘라 넣는데, 그걸 키에 넣으면 본문 없는 My Clippings 북마크와 갈린다.
    raw = "" if c.clip_type == "bookmark" else (c.content or "")
    m = _COLOR_TAG.match(raw)
    color = m.group(1) if m else None
    body = strip_color_tag(raw).strip()

    loc = c.location_start if c.kl_converted else None
    ck = compute_clip_key(bk, clip_type=c.clip_type, content=raw, loc_start=loc,
                          source="kindle")

    short = c.clip_type != "bookmark" and len(normalize_content(raw)) <= 2
    position = {k: v for k, v in {
        "source": primary_source,
        "char_start": c.char_start,
        "page": c.page,
        "location_start": loc,
        "location_end": c.location_end if c.kl_converted else None,
        "color": color,
    }.items() if v is not None}

    props: dict = {
        "Title":          {"title": _rt(body)},
        "Book Key":       {"rich_text": _rt(bk)},
        "Medium":         {"select": {"name": "kindle"}},
        "Primary Source": {"select": {"name": primary_source}},
        "Sources":        {"multi_select": [{"name": primary_source}]},
        "Content Origin": {"select": {"name": "recovered" if c.recovered else "kfx-original"}},
        "Positions":      {"rich_text": _rt(json.dumps([position], ensure_ascii=False))},
        "Type":           {"select": {"name": c.clip_type}},
        "Location Start": {"number": loc},
        "Location End":   {"number": c.location_end if c.kl_converted else None},
        "Page":           {"number": c.page},
        "Chapter":        {"rich_text": _rt(c.chapter or "")},
        "Color":          {"select": {"name": color} if color else None},
        "Recovered":      {"checkbox": bool(c.recovered)},
        "Needs Review":   {"checkbox": bool(ck.needs_review or short)},
    }
    if ck.key:
        props["Clip Key"] = {"rich_text": _rt(ck.key)}
    if book_page_id:
        props["Book"] = {"relation": [{"id": book_page_id}]}
    added = _iso(c.added_date)
    if added:
        props["Added"] = {"date": {"start": added}}
    if extracted_at:
        props["Extracted At"] = {"date": {"start": extracted_at}}
    return Row(c, ck.key, props)


def _existing_keys(api: _NotionAPI, db_id: str, bk: str) -> dict:
    """이 책(Book Key)의 기존 row — {clip_key: page_id}."""
    out, cursor = {}, None
    while True:
        body = {"filter": {"property": "Book Key", "rich_text": {"equals": bk}},
                "page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        r = api.post(f"/databases/{_clean_id(db_id)}/query", json=body)
        if r.status_code >= 400:
            _fail(r, "Clippings DB 조회")
        data = r.json()
        for page in data.get("results", []):
            rt = page["properties"].get("Clip Key", {}).get("rich_text", [])
            key = "".join(t.get("plain_text", "") for t in rt)
            if key:
                out[key] = page["id"]
        if not data.get("has_more"):
            return out
        cursor = data.get("next_cursor")


def _ensure_cover(api: _NotionAPI, page_id: str, existing_cover: Optional[dict],
                  title: str, author: str) -> None:
    """표지가 이미 있으면 손대지 않는다 — 사용자가 손으로 바꾼 표지를 지킨다.

    KFX 내장 표지는 로컬 파일이라 Notion URL로 못 쓴다 — 외부 검색(알라딘→Yes24→
    Google Books, `_get_cover_url`)만 쓴다. 못 찾으면 비운다 — placeholder
    (`NO_COVER_IMG`)를 넣으면 나중에 진짜 표지로 채울 때 "이미 있음"으로 오판된다.
    """
    if existing_cover:
        return
    url = _get_cover_url(title, author)
    if not url:
        return
    r = api.patch(f"/pages/{_clean_id(page_id)}",
                  json={"cover": {"type": "external", "external": {"url": hi_res(url)}}})
    if r.status_code >= 400:
        _fail(r, f"표지 설정 ({title})")


def _clippings_data_source_id(views_api: _NotionAPI, clippings_db: str) -> str:
    r = views_api.get(f"/databases/{_clean_id(clippings_db)}")
    if r.status_code >= 400:
        _fail(r, "Clippings DB data_source 조회")
    return r.json()["data_sources"][0]["id"]


def _has_clippings_view(views_api: _NotionAPI, book_page_id: str,
                        clippings_ds_id: str) -> bool:
    """책 페이지에 이미 이 Clippings 뷰가 있는지 — 매 동기화마다 새로 만들지
    않기 위한 확인. child_database 블록의 원본 data_source 로 판별한다."""
    r = views_api.get(f"/blocks/{_clean_id(book_page_id)}/children", params={"page_size": 100})
    if r.status_code >= 400:
        return False
    for block in r.json().get("results", []):
        if block.get("type") != "child_database":
            continue
        rd = views_api.get(f"/databases/{block['id']}")
        if rd.status_code >= 400:
            continue
        if any(ds["id"] == clippings_ds_id for ds in rd.json().get("data_sources", [])):
            return True
    return False


def ensure_clippings_view(views_api: _NotionAPI, book_page_id: str,
                          clippings_ds_id: str) -> None:
    """책 페이지 안에 `Book` = 이 책으로 거른 Clippings 실시간 보기를 심는다.

    데이터는 한 벌이다 — 이 뷰는 사본이 아니라 Clippings DB 를 필터링해서
    보여주는 창(linked database view, Notion API 2025-09-03 `create_database`).
    사용자가 여기서 고치면 Clippings DB 원본이 그대로 바뀐다.
    """
    if _has_clippings_view(views_api, book_page_id, clippings_ds_id):
        return
    r = views_api.post("/views", json={
        "create_database": {"parent": {"type": "page_id", "page_id": _clean_id(book_page_id)}},
        "data_source_id": clippings_ds_id,
        "name": "클리핑",
        "type": "table",
        "filter": {"property": "Book", "relation": {"contains": _clean_id(book_page_id)}},
        "sorts": [{"property": "Location Start", "direction": "ascending"}],
    })
    if r.status_code >= 400:
        _fail(r, "클리핑 뷰 생성")
    db_id = r.json()["parent"]["database_id"]
    views_api.patch(f"/databases/{db_id}", json={"title": _rt("클리핑")})


def _book_page(api: _NotionAPI, books_db: str, title: str, author: str,
               bk: str, primary_source: str,
               views_api: Optional[_NotionAPI] = None,
               clippings_ds_id: Optional[str] = None) -> str:
    """통합 Books DB 의 책 페이지 — `Book Key` 로 찾고, 없으면 만든다.

    이미 있으면 서지 속성은 건드리지 않는다 (종이책 쪽이 먼저 만들었을 수 있고,
    그 서지는 알라딘 정본이다 — §8.2). 새로 만들 때는 알라딘 조회를 아직 안
    하므로 킨들 제목·저자로 표시하고 `Needs Book Review` 를 세운다. 표지는
    있든 새로 만들든 매번 `_ensure_cover` 로 확인한다 — 기존 표지는 보존된다.
    `views_api`/`clippings_ds_id` 가 주어지면 클리핑 실시간 보기도 확인·심는다.
    """
    r = api.post(f"/databases/{_clean_id(books_db)}/query", json={
        "filter": {"property": "Book Key", "rich_text": {"equals": bk}}, "page_size": 1})
    if r.status_code >= 400:
        _fail(r, f"Books DB 조회 ({title})")
    hits = r.json().get("results", [])
    if hits:
        page = hits[0]
        _ensure_cover(api, page["id"], page.get("cover"), title, author)
        if views_api is not None:
            ensure_clippings_view(views_api, page["id"], clippings_ds_id)
        return page["id"]
    r = api.post("/pages", json={
        "parent": {"database_id": _clean_id(books_db)},
        "properties": {
            "Title":             {"title": _rt(title)},
            "Author":            {"rich_text": _rt(author)},
            "Kindle Title":      {"rich_text": _rt(title)},
            "Kindle Author":     {"rich_text": _rt(author)},
            "Book Key":          {"rich_text": _rt(bk)},
            "Primary Medium":    {"select": {"name": "kindle"}},
            "Sources":           {"multi_select": [{"name": primary_source}]},
            "Needs Book Review": {"checkbox": True},
        },
    })
    if r.status_code >= 400:
        _fail(r, f"Books DB 페이지 생성 ({title})")
    page = r.json()
    _ensure_cover(api, page["id"], page.get("cover"), title, author)
    if views_api is not None:
        ensure_clippings_view(views_api, page["id"], clippings_ds_id)
    return page["id"]


def plan_rows(clips: Iterable[Clipping], *, primary_source: str,
              extracted_at: Optional[str],
              book_pages: Optional[dict] = None) -> tuple[list[Row], UpsertResult]:
    """네트워크 없이 row 를 만든다 (dry-run·테스트용). book_pages: {title: page_id}."""
    result, rows = UpsertResult(), []
    for c in clips:
        bk = book_key(c.book_title, c.author)
        row = build_row(c, bk=bk, primary_source=primary_source,
                        book_page_id=(book_pages or {}).get(c.book_title),
                        extracted_at=extracted_at)
        if row is None:
            result.excluded += 1
        elif row.clip_key is None:
            result.keyless += 1
        else:
            rows.append(row)
    return rows, result


def upsert_clippings(clips: list[Clipping], *, token: str, clippings_db: str,
                     books_db: str, primary_source: str,
                     extracted_at: Optional[str], log=print,
                     ensure_views: bool = True) -> UpsertResult:
    api = _NotionAPI(token)
    views_api = clippings_ds_id = None
    if ensure_views:
        views_api = _NotionAPI(token, version=_VIEWS_API_VERSION)
        clippings_ds_id = _clippings_data_source_id(views_api, clippings_db)

    by_book: dict[tuple, list[Clipping]] = {}
    for c in clips:
        by_book.setdefault((c.book_title, c.author), []).append(c)

    total = UpsertResult()
    for (title, author), book_clips in by_book.items():
        page_id = _book_page(api, books_db, title, author,
                             book_key(title, author), primary_source,
                             views_api=views_api, clippings_ds_id=clippings_ds_id)
        rows, res = plan_rows(book_clips, primary_source=primary_source,
                              extracted_at=extracted_at, book_pages={title: page_id})
        total.keyless += res.keyless
        total.excluded += res.excluded
        existing = _existing_keys(api, clippings_db, book_key(title, author))

        seen: set = set()
        for row in rows:
            if row.clip_key in seen:
                # 같은 실행 안에서 같은 키 — 한 row 로 합친다 (§7 신원 정의대로)
                continue
            seen.add(row.clip_key)
            pid = existing.get(row.clip_key)
            if pid:
                r = api.patch(f"/pages/{_clean_id(pid)}", json={"properties": row.properties})
                ok_bucket = "updated"
            else:
                r = api.post("/pages", json={"parent": {"database_id": _clean_id(clippings_db)},
                                             "properties": row.properties})
                ok_bucket = "created"
            if r.status_code >= 400:
                total.errors.append(f"{title} L{row.clip.location_start}: "
                                    f"{r.status_code} {r.text[:200]}")
                continue
            setattr(total, ok_bucket, getattr(total, ok_bucket) + 1)
        log(f"  {title[:40]}: 생성·갱신 {len(seen)} / 키 없음 {res.keyless}")
    return total
