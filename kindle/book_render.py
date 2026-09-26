"""Book-page rendering — a read-only copy of Clippings DB drawn into the
Books DB page body, inside a marked managed region only.

## Design (user decision, 2026-09-23 via 리딩총괄2)

Option 1: the book page body is **read-only rendering**. All edits happen
in the Clippings DB — this is never a second source of truth. Re-rendered
on every sync, but only for books whose clippings actually changed in that
run (see `upsert_clippings(..., render=True)` in `clippings_db.py`).

## Managed region

Bounded by two `callout` blocks carrying a small `code`-styled tag
(`_START_TAG` / `_END_TAG`) so detection survives wording/language edits.
The start callout doubles as the user-facing disclaimer (with a link to
the Clippings DB). Content between the markers is fully replaced on each
render; nothing outside the markers is ever touched — if the markers are
missing, both are appended fresh at the *end* of the existing page content
(never inserted mid-page), so a page with markers can't lose anything a
person wrote elsewhere on it.

## Format (A+C merged mockup, user-approved 2026-09-23)

Chapter → `toggle` (collapsed) → per clipping: a `quote` colored by the
highlight color, then a separate grey italic `paragraph` for
`L<loc> · p.<page> · <date> <time>` (Location/page/time only — no color
name text, the quote color already carries it).

Kindle's 6 observed colors (`COLOR_CENSUS.md`) map to Notion's palette;
`dark_blue`→`blue`, and `blue`→`purple` to avoid collision (user decision).
"""
from __future__ import annotations

import time
from typing import Optional

from kindle.notion_export import _NotionAPI, _clean_id, _fail

_START_TAG = "[clippings-managed:start]"
_END_TAG = "[clippings-managed:end]"

# 렌더링 제외 책 (사용자 결정, 2026-09-26): 이 방식에 너무 큰 책.
# 블랙리스트에 있으면 관리 영역을 만들지도 않고, **이미 있으면 영역째
# 걷어 낸다**(마커 포함) — 더 이상 자동 관리하지 않는 책이기 때문이다.
# 키는 book_key(title, author) — 아래 _MAX_* 가드와 별개로 사람이
# 명시적으로 뺀 책을 담는다.
RENDER_BLACKLIST = {
    # 성경전서 새번역 ver.1 — 523건/챕터 134개. 최상위 청크가 여러 번
    # 갈라지는 규모라 Notion 의 읽기-직후-쓰기 지연에 계속 걸렸다.
    "t:442c092900c55f62",
}

# 규모 가드 — 최상위 블록(챕터 토글)이 90개를 넘으면 여러 번에 나눠 붙여야
# 하고, 그 경로에서 순서가 깨지는 사고가 실제로 났다(성경전서). 이 한도를
# 넘는 책은 **자동으로 건너뛰고 로그만 남긴다** — 블랙리스트에 없는 새 책이
# 이만큼 커져도 같은 사고가 반복되지 않도록 하는 안전장치다.
_MAX_TOP_LEVEL_BLOCKS = 90
_MAX_PER_TOGGLE_BLOCKS = 90

NOTION_COLOR = {"yellow": "yellow", "dark_blue": "blue", "pink": "pink",
               "blue": "purple", "green": "green", "orange": "orange", None: "default"}


def _rt(text: str, **ann) -> dict:
    base = {"bold": False, "italic": False, "strikethrough": False,
           "underline": False, "code": False, "color": "default"}
    base.update(ann)
    return {"type": "text", "text": {"content": text}, "annotations": base}


def _link(text: str, url: str) -> dict:
    return {"type": "text", "text": {"content": text, "link": {"url": url}},
           "annotations": {"bold": False, "italic": False, "strikethrough": False,
                           "underline": False, "code": False, "color": "gray"}}


def _clippings_db_url(clippings_db: str) -> str:
    return f"https://www.notion.so/{_clean_id(clippings_db)}"


def _start_marker(clippings_db: str) -> dict:
    return {"object": "block", "type": "callout", "callout": {
        "icon": {"type": "emoji", "emoji": "🔄"},
        "color": "gray_background",
        "rich_text": [
            _rt("이 아래 내용은 ", color="gray", italic=True),
            _link("Clippings DB", _clippings_db_url(clippings_db)),
            _rt("에서 자동 생성됩니다. 여기서 고쳐도 다음 동기화 때 덮어씌워집니다 — "
               "편집은 Clippings DB에서 하세요. ", color="gray", italic=True),
            _rt(_START_TAG, code=True, color="gray"),
        ],
    }}


def _end_marker() -> dict:
    return {"object": "block", "type": "callout", "callout": {
        "icon": {"type": "emoji", "emoji": "⏹"},
        "color": "gray_background",
        "rich_text": [_rt("자동 생성 영역 끝 ", color="gray", italic=True),
                     _rt(_END_TAG, code=True, color="gray")],
    }}


def _is_marker(block: dict, tag: str) -> bool:
    if block.get("type") != "callout":
        return False
    for span in block["callout"].get("rich_text", []):
        if tag in span.get("plain_text", span.get("text", {}).get("content", "")):
            return True
    return False


def _meta_text(loc: Optional[int], page: Optional[int], added: Optional[str]) -> str:
    loc_part = (f"L{loc}" if loc is not None else "") + (f" · p.{page}" if page else "")
    added_part = added[:16].replace("T", " ") if added else ""
    return "  ".join(p for p in (loc_part, added_part) if p)


def _clip_blocks(title: str, color: Optional[str], loc, page, added) -> list:
    return [
        {"object": "block", "type": "quote",
         "quote": {"rich_text": [_rt(title)], "color": NOTION_COLOR.get(color, "default")}},
        {"object": "block", "type": "paragraph",
         "paragraph": {"rich_text": [_rt(_meta_text(loc, page, added), italic=True, color="gray")]}},
    ]


def build_managed_children(clips: list[dict]) -> list:
    """clips: list of {"title","loc","page","color","chapter","added"} sorted by loc.

    Returns the chapter `toggle` block *shells only* (empty children) — the
    per-clipping blocks are appended afterward via a separate call per
    toggle, because Notion's inline nested-children support is capped and
    a chapter can hold hundreds of clippings (e.g. the 523-clipping Bible).
    Returns `(shells, per_chapter_children)` so the caller can create the
    shells first, then fill each by its returned block id.
    """
    by_chapter: dict[str, list] = {}
    order: list[str] = []
    for c in clips:
        ch = c["chapter"] or "(챕터 정보 없음)"
        if ch not in by_chapter:
            by_chapter[ch] = []
            order.append(ch)
        by_chapter[ch].append(c)

    shells, per_chapter = [], []
    for ch in order:
        items = by_chapter[ch]
        shells.append({"object": "block", "type": "toggle",
                       "toggle": {"rich_text": [_rt(f"{ch}  ({len(items)}개)")]}})
        children = []
        for c in items:
            children.extend(_clip_blocks(c["title"], c["color"], c["loc"], c["page"], c["added"]))
        per_chapter.append(children)
    return shells, per_chapter


def fetch_book_clippings(api: _NotionAPI, clippings_db: str, book_page_id: str) -> list[dict]:
    out, cursor = [], None
    while True:
        body = {"filter": {"property": "Book", "relation": {"contains": _clean_id(book_page_id)}},
                "sorts": [{"property": "Location Start", "direction": "ascending"}],
                "page_size": 100}
        if cursor:
            body["start_cursor"] = cursor
        r = api.post(f"/databases/{_clean_id(clippings_db)}/query", json=body)
        if r.status_code >= 400:
            _fail(r, "Clippings DB 조회 (렌더링)")
        data = r.json()
        for row in data.get("results", []):
            p = row["properties"]
            added = (p["Added"]["date"] or {}).get("start") if p["Added"]["date"] else None
            out.append({
                "title": "".join(t.get("plain_text", "") for t in p["Title"]["title"]),
                "loc": p["Location Start"]["number"],
                "page": p["Page"]["number"],
                "color": p["Color"]["select"]["name"] if p["Color"]["select"] else None,
                "chapter": "".join(t.get("plain_text", "") for t in p["Chapter"]["rich_text"]),
                "added": added,
            })
        if not data.get("has_more"):
            return out
        cursor = data.get("next_cursor")


def _find_markers(api: _NotionAPI, book_page_id: str):
    """(start_id, end_id, ids_between) or (None, None, []) if not present."""
    ids, cursor = [], None
    blocks = []
    while True:
        params = {"page_size": 100}
        if cursor:
            params["start_cursor"] = cursor
        r = api.get(f"/blocks/{_clean_id(book_page_id)}/children", params=params)
        if r.status_code >= 400:
            _fail(r, "책 페이지 블록 조회")
        data = r.json()
        blocks.extend(data.get("results", []))
        if not data.get("has_more"):
            break
        cursor = data.get("next_cursor")

    start_idx = next((i for i, b in enumerate(blocks) if _is_marker(b, _START_TAG)), None)
    end_idx = next((i for i, b in enumerate(blocks) if _is_marker(b, _END_TAG)), None)
    if start_idx is None or end_idx is None or end_idx <= start_idx:
        return None, None, []
    between = [b["id"] for b in blocks[start_idx + 1:end_idx]]
    return blocks[start_idx]["id"], blocks[end_idx]["id"], between


def _append_children(api: _NotionAPI, block_id: str, children: list, after: Optional[str] = None) -> None:
    """자식 블록을 **한 번에** 붙인다.

    ⚠️ 여러 청크로 나눠 붙이던 이전 구현은 두 차례 사고를 냈다(성경전서 —
    Notion 의 읽기-직후-쓰기 지연 때문에 다음 청크의 `after` 커서가 옛
    상태의 블록을 가리켜 순서가 통째로 어긋남). 그래서 이 함수는 이제
    **단일 청크만** 받는다 — 규모를 넘는 책은 `render_book` 의 가드가
    애초에 걸러서 이 함수까지 오지 않는다. 호출부는 `len(children) <=
    _MAX_TOP_LEVEL_BLOCKS` 를 보장해야 한다.
    """
    if len(children) > _MAX_TOP_LEVEL_BLOCKS:
        raise RuntimeError(f"단일 청크 한도 초과 ({len(children)} > {_MAX_TOP_LEVEL_BLOCKS}) — "
                          "render_book 의 규모 가드가 먼저 걸렀어야 합니다.")
    body: dict = {"children": children}
    if after:
        body["after"] = _clean_id(after)
    r = api.patch(f"/blocks/{_clean_id(block_id)}/children", json=body)
    if r.status_code >= 400:
        _fail(r, "블록 추가 (렌더링)")


def render_book(api: _NotionAPI, clippings_db: str, book_page_id: str,
                bk: str = "", log=print) -> int:
    """책 페이지의 관리 영역을 Clippings DB 최신 내용으로 다시 그린다.

    반환값은 그린 클리핑 수(건너뛰면 0). 마커가 없으면(첫 렌더) 페이지 맨
    끝에 새로 만든다 — 기존 내용 중간에 끼워 넣지 않는다.

    - `bk` 가 `RENDER_BLACKLIST` 에 있으면 **영역째 걷어 내고**(마커 포함)
      0 을 돌려준다 — 더 이상 자동 관리하지 않는 책이다.
    - 규모 가드(`_MAX_TOP_LEVEL_BLOCKS`)를 넘으면 새로 그리지 않고 0 을
      돌려준다 — 청크를 나눠 붙이는 경로에서 순서가 깨지는 사고(성경전서)
      를 구조적으로 막는다.
    """
    if bk in RENDER_BLACKLIST:
        log(f"    렌더링 제외(블랙리스트): {bk}")
        _retire_region(api, book_page_id)
        return 0

    clips = fetch_book_clippings(api, clippings_db, book_page_id)
    shells, per_chapter_children = build_managed_children(clips)
    if (len(shells) > _MAX_TOP_LEVEL_BLOCKS
            or any(len(c) > _MAX_PER_TOGGLE_BLOCKS for c in per_chapter_children)):
        log(f"    렌더링 건너뜀 — 규모 초과 (챕터 {len(shells)}개, "
            f"최대 클리핑 {max((len(c) // 2 for c in per_chapter_children), default=0)}개)")
        return 0

    start_id, end_id, between_ids = _find_markers(api, book_page_id)
    for bid in between_ids:
        r = api.delete(f"/blocks/{_clean_id(bid)}")
        if r.status_code >= 400:
            _fail(r, "옛 렌더링 블록 삭제")

    # ⚠️ 삭제 직후 바로 새 내용을 넣으면 경쟁 상태가 난다 — 챕터 134개짜리
    # 책(성경전서) 실측에서 삭제가 눈에 반영되기 전에 다음 청크를 삽입해
    # 뒤쪽 44개 챕터가 옛것·새것 둘 다 남는 사고가 실제로 났다. 빈 것을
    # 다시 확인할 때까지 기다린다.
    if start_id is not None:
        for _ in range(20):
            _, _, still_there = _find_markers(api, book_page_id)
            if not still_there:
                break
            for bid in still_there:
                api.delete(f"/blocks/{_clean_id(bid)}")
            time.sleep(1.5)
        else:
            raise RuntimeError(f"관리 영역을 못 비웠습니다 (book_page_id={book_page_id}) — "
                              "손으로 확인 후 다시 시도하세요.")

    if start_id is None:
        r = api.patch(f"/blocks/{_clean_id(book_page_id)}/children",
                      json={"children": [_start_marker(clippings_db), _end_marker()]})
        if r.status_code >= 400:
            _fail(r, "관리 영역 마커 생성")
        new_ids = [b["id"] for b in r.json()["results"]]
        start_id = new_ids[0]

    # 규모 가드 덕분에 여기부터는 항상 한 번에 붙는다 — 응답 순서·GET 지연을
    # 쓸 일이 없어 순서가 깨질 경로 자체가 없다.
    _append_children(api, book_page_id, shells, after=start_id)
    _, _, toggle_ids = _find_markers(api, book_page_id)
    if len(toggle_ids) != len(shells):
        raise RuntimeError(f"챕터 토글 수 불일치 (book_page_id={book_page_id}, "
                          f"기대 {len(shells)} / 실제 {len(toggle_ids)}) — 손으로 확인하세요.")
    for toggle_id, children in zip(toggle_ids, per_chapter_children):
        _append_children(api, toggle_id, children)

    return len(clips)


def _retire_region(api: _NotionAPI, book_page_id: str) -> None:
    """관리 영역을 통째로 걷어 낸다 — 마커 사이의 블록과 마커 두 개 모두.

    블랙리스트에 들어간 책 전용. 영역 밖의 다른 내용은 절대 건드리지 않는다.
    마커가 없으면 아무것도 하지 않는다.
    """
    start_id, end_id, between_ids = _find_markers(api, book_page_id)
    if start_id is None:
        return
    for bid in between_ids:
        r = api.delete(f"/blocks/{_clean_id(bid)}")
        if r.status_code >= 400:
            _fail(r, "관리 영역 블록 삭제 (retire)")
    api.delete(f"/blocks/{_clean_id(start_id)}")
    api.delete(f"/blocks/{_clean_id(end_id)}")
