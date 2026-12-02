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


def _book_page(api: _NotionAPI, books_db: str, title: str, author: str,
               bk: str, primary_source: str) -> str:
    """통합 Books DB 의 책 페이지 — `Book Key` 로 찾고, 없으면 만든다.

    이미 있으면 서지 속성은 건드리지 않는다 (종이책 쪽이 먼저 만들었을 수 있고,
    그 서지는 알라딘 정본이다 — §8.2). 새로 만들 때는 알라딘 조회를 아직 안
    하므로 킨들 제목·저자로 표시하고 `Needs Book Review` 를 세운다. 표지는
    있든 새로 만들든 매번 `_ensure_cover` 로 확인한다 — 기존 표지는 보존된다.

    ⚠️ 클리핑 실시간 보기(linked database view)는 시도했다가 폐기됐다
    (2026-09-23, 사용자 결정 — "Notion 의 모든 보기 형태가 부적합하다") —
    `kindle/book_render.py` 의 책 페이지 관리 영역 렌더링으로 대체됐다.
    """
    r = api.post(f"/databases/{_clean_id(books_db)}/query", json={
        "filter": {"property": "Book Key", "rich_text": {"equals": bk}}, "page_size": 1})
    if r.status_code >= 400:
        _fail(r, f"Books DB 조회 ({title})")
    hits = r.json().get("results", [])
    if hits:
        page = hits[0]
        _ensure_cover(api, page["id"], page.get("cover"), title, author)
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


def diff_against_notion(clips: list[Clipping], *, token: str, clippings_db: str,
                        primary_source: str, extracted_at: Optional[str]) -> dict:
    """읽기 전용 — 실제로 새로 만들어질 행과 갱신될 행을 키 단위로 센다.

    드라이런용. 쓰지 않는다.
    """
    api = _NotionAPI(token)
    by_book: dict[tuple, list[Clipping]] = {}
    for c in clips:
        by_book.setdefault((c.book_title, c.author), []).append(c)
    out = {"new": 0, "existing": 0, "per_book": {}}
    for (title, author), book_clips in by_book.items():
        rows, _ = plan_rows(book_clips, primary_source=primary_source,
                            extracted_at=extracted_at, book_pages={})
        existing = _existing_keys(api, clippings_db, book_key(title, author))
        keys = {r.clip_key for r in rows}
        new = len(keys - set(existing))
        out["new"] += new
        out["existing"] += len(keys & set(existing))
        out["per_book"][title] = {"new": new, "existing": len(keys & set(existing))}
    return out


def upsert_clippings(clips: list[Clipping], *, token: str, clippings_db: str,
                     books_db: str, primary_source: str,
                     extracted_at: Optional[str], log=print,
                     render: bool = True,
                     skip_existing: bool = False) -> UpsertResult:
    """`render=True`(기본)면 새 클리핑이 생긴 책만 책 페이지 관리 영역을
    다시 그린다(`kindle/book_render.py`) — 갱신뿐인 책은 안 건드려 매 동기화
    마다 API 를 낭비하지 않는다(사용자 결정 2026-09-23: "바뀐 책만 다시 그려
    요청 수를 아끼십시오").

    `skip_existing=True` 면 이미 Notion 에 같은 `Clip Key` 가 있는 row 는
    PATCH 하지 않고 건너뛴다 (GitHub Actions 자동 증분 동기화용 — 수천 건
    불필요한 PATCH 방지)."""
    api = _NotionAPI(token)

    by_book: dict[tuple, list[Clipping]] = {}
    for c in clips:
        by_book.setdefault((c.book_title, c.author), []).append(c)

    total = UpsertResult()
    for (title, author), book_clips in by_book.items():
        bk = book_key(title, author)
        existing = _existing_keys(api, clippings_db, bk)
        rows, res = plan_rows(book_clips, primary_source=primary_source,
                              extracted_at=extracted_at, book_pages={})
        total.keyless += res.keyless
        total.excluded += res.excluded

        # Fast-path: skip book completely if skip_existing and nothing new to insert
        if skip_existing:
            new_keys = [r.clip_key for r in rows if r.clip_key and r.clip_key not in existing]
            if not new_keys:
                from kindle.book_render import RENDER_BLACKLIST
                if bk not in RENDER_BLACKLIST:
                    total.updated += len({r.clip_key for r in rows if r.clip_key in existing})
                    continue

        page_id = _book_page(api, books_db, title, author, bk, primary_source)
        rows, _ = plan_rows(book_clips, primary_source=primary_source,
                            extracted_at=extracted_at, book_pages={title: page_id})

        seen: set = set()
        book_created = 0
        book_skipped = 0
        for row in rows:
            if row.clip_key in seen:
                # 같은 실행 안에서 같은 키 — 한 row 로 합친다 (§7 신원 정의대로)
                continue
            seen.add(row.clip_key)
            pid = existing.get(row.clip_key)
            if pid:
                if skip_existing:
                    book_skipped += 1
                    total.updated += 1
                    continue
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
            if ok_bucket == "created":
                book_created += 1
        if skip_existing:
            log(f"  {title[:40]}: 신규 {book_created} / 기존 스킵 {book_skipped} / 키 없음 {res.keyless}")
        else:
            log(f"  {title[:40]}: 생성·갱신 {len(seen)} / 키 없음 {res.keyless}")

        if render:
            from kindle.book_render import RENDER_BLACKLIST, render_book
            # 블랙리스트 책은 새 클리핑이 없어도 매번 불러 관리 영역을
            # 걷어 낸다(멱등 — 마커가 없으면 아무것도 안 함).
            if book_created > 0 or bk in RENDER_BLACKLIST:
                n = render_book(api, clippings_db, page_id, bk=bk, log=log)
                if n:
                    log(f"    렌더링: {n}건")
    return total
