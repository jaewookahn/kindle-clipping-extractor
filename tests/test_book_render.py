from kindle.book_render import (
    _END_TAG,
    _MAX_PER_TOGGLE_BLOCKS,
    _MAX_TOP_LEVEL_BLOCKS,
    _START_TAG,
    _end_marker,
    _find_markers,
    _is_marker,
    _start_marker,
    RENDER_BLACKLIST,
    build_managed_children,
    NOTION_COLOR,
)


def test_bible_is_blacklisted():
    from kindle.keys import book_key
    assert book_key("성경전서 새번역 ver.1", "대한성서공회") in RENDER_BLACKLIST


def test_size_limits_match_single_chunk_append():
    # _append_children 은 단일 청크만 받는다 — 가드는 그 한도와 일치해야 한다
    assert _MAX_TOP_LEVEL_BLOCKS <= 90
    assert _MAX_PER_TOGGLE_BLOCKS <= 90


def test_color_mapping_avoids_blue_collision():
    assert NOTION_COLOR["dark_blue"] == "blue"
    assert NOTION_COLOR["blue"] == "purple"
    assert NOTION_COLOR["yellow"] == "yellow"
    assert NOTION_COLOR[None] == "default"


def test_start_and_end_markers_are_self_identifying():
    start = _start_marker("db-id")
    end = _end_marker()
    assert _is_marker(start, _START_TAG)
    assert _is_marker(end, _END_TAG)
    assert not _is_marker(start, _END_TAG)
    assert not _is_marker(end, _START_TAG)
    assert not _is_marker({"type": "paragraph", "paragraph": {"rich_text": []}}, _START_TAG)


def test_start_marker_links_to_clippings_db():
    start = _start_marker("abcd1234")
    urls = [s["text"].get("link", {}).get("url") for s in start["callout"]["rich_text"]
           if s["text"].get("link")]
    assert any("abcd1234" in u for u in urls)


def _clip(chapter, loc, color=None, page=None, added="2026-08-25T21:41:34"):
    return {"title": f"clip at {loc}", "loc": loc, "page": page,
           "color": color, "chapter": chapter, "added": added}


def test_build_managed_children_groups_by_chapter_in_order():
    clips = [_clip("1장", 10), _clip("1장", 20), _clip("2장", 30)]
    shells, per_chapter = build_managed_children(clips)
    assert [s["toggle"]["rich_text"][0]["text"]["content"] for s in shells] == \
        ["1장  (2개)", "2장  (1개)"]
    assert len(per_chapter[0]) == 4   # 2 clips * (quote+meta)
    assert len(per_chapter[1]) == 2


def test_missing_chapter_falls_back_to_placeholder():
    shells, _ = build_managed_children([_clip("", 5), _clip(None, 6)])
    assert len(shells) == 1
    assert "챕터 정보 없음" in shells[0]["toggle"]["rich_text"][0]["text"]["content"]


def test_quote_color_and_meta_text_shape():
    shells, per_chapter = build_managed_children([_clip("1장", 113, color="dark_blue", page=109)])
    quote, meta = per_chapter[0]
    assert quote["type"] == "quote"
    assert quote["quote"]["color"] == "blue"
    meta_text = meta["paragraph"]["rich_text"][0]["text"]["content"]
    assert meta_text == "L113 · p.109  2026-08-25 21:41"
    assert meta["paragraph"]["rich_text"][0]["annotations"]["color"] == "gray"


def test_meta_text_omits_missing_page():
    shells, per_chapter = build_managed_children([_clip("1장", 113, page=None)])
    _, meta = per_chapter[0]
    assert meta["paragraph"]["rich_text"][0]["text"]["content"] == "L113  2026-08-25 21:41"


class _FakeApi:
    """페이지의 자식 블록 목록만 흉내낸다 — 네트워크 없음."""
    def __init__(self, blocks):
        self._blocks = blocks

    def get(self, path, **kw):
        class R:
            status_code = 200
            def json(_self):
                return {"results": self._blocks, "has_more": False}
        R.json = lambda _self, blocks=self._blocks: {"results": blocks, "has_more": False}
        return R()


def test_find_markers_locates_region_between_tags():
    start = _start_marker("db")
    start["id"] = "start-id"
    end = _end_marker()
    end["id"] = "end-id"
    middle = [{"id": "a", "type": "quote"}, {"id": "b", "type": "paragraph"}]
    other_before = {"id": "before", "type": "paragraph", "paragraph": {"rich_text": []}}
    other_after = {"id": "after", "type": "paragraph", "paragraph": {"rich_text": []}}
    blocks = [other_before, start, *middle, end, other_after]

    api = _FakeApi(blocks)
    start_id, end_id, between = _find_markers(api, "page-id")
    assert start_id == "start-id"
    assert end_id == "end-id"
    assert between == ["a", "b"]


def test_find_markers_returns_none_when_absent():
    api = _FakeApi([{"id": "x", "type": "paragraph", "paragraph": {"rich_text": []}}])
    start_id, end_id, between = _find_markers(api, "page-id")
    assert (start_id, end_id, between) == (None, None, [])
