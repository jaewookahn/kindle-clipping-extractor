import json

from kindle.clippings_db import build_row, plan_rows
from kindle.keys import book_key, compute_clip_key
from kindle.models import Clipping


def _clip(**kw):
    base = dict(book_title="먼저 온 미래", author="장강명", clip_type="highlight",
                location_start=113, location_end=118, char_start=5391, kl_converted=True,
                page=12, content="[dark_blue] 이 문장은 충분히 길다.", added_date="2026-08-25 21:41:34",
                chapter="1장 › 1.1")
    base.update(kw)
    return Clipping(**base)


def _props(c, **kw):
    return build_row(c, bk=book_key(c.book_title, c.author), primary_source="kindle-ksdk",
                     book_page_id=kw.get("book_page_id"), extracted_at=None)


def _text(prop):
    return "".join(t["text"]["content"] for t in prop)


def test_key_matches_spec_and_uses_post_kl_location():
    c = _clip()
    row = _props(c)
    bk = book_key(c.book_title, c.author)
    assert row.clip_key == compute_clip_key(bk, "highlight", c.content, loc_start=113).key
    assert row.properties["Location Start"]["number"] == 113


def test_color_tag_moves_to_color_and_out_of_title():
    p = _props(_clip()).properties
    assert p["Color"]["select"]["name"] == "dark_blue"
    assert _text(p["Title"]["title"]) == "이 문장은 충분히 길다."


def test_no_kl_conversion_means_no_key():
    # KL 맵이 없어 raw offset 이 남은 클리핑에 키를 만들면 My Clippings 쪽과 갈라진다
    row = _props(_clip(kl_converted=False, location_start=5391))
    assert row.clip_key is None
    assert row.properties["Location Start"]["number"] is None


def test_positions_keeps_raw_char_offset():
    p = _props(_clip()).properties
    pos = json.loads(_text(p["Positions"]["rich_text"]))
    assert pos == [{"source": "kindle-ksdk", "char_start": 5391, "page": 12,
                    "location_start": 113, "location_end": 118, "color": "dark_blue"}]


def test_short_highlight_needs_review_but_bookmark_does_not():
    assert _props(_clip(content="[yellow] 그")).properties["Needs Review"]["checkbox"] is True
    bm = _props(_clip(clip_type="bookmark", content=""))
    assert bm.clip_key is not None
    assert bm.properties["Needs Review"]["checkbox"] is False


def test_bookmark_ignores_filled_snippet():
    # fill_clipping_text 가 북마크에 한 글자("에")를 넣어도 키는 본문 없는 식이어야 한다
    c = _clip(clip_type="bookmark", content="에")
    row = _props(c)
    bk = book_key(c.book_title, c.author)
    assert row.clip_key == compute_clip_key(bk, "bookmark", "", loc_start=113).key
    assert _text(row.properties["Title"]["title"]) == ""


def test_user_owned_and_undecided_fields_are_never_written():
    p = _props(_clip()).properties
    for k in ("Device", "Tags", "Note", "Paraphrase", "Superseded By", "Attached To",
              "Extract Source"):
        assert k not in p


def test_plan_excludes_last_position_and_counts_keyless():
    rows, res = plan_rows([_clip(), _clip(clip_type="last_position"),
                           _clip(kl_converted=False)],
                          primary_source="kindle-kfx", extracted_at=None)
    assert len(rows) == 1 and res.excluded == 1 and res.keyless == 1


def test_long_body_is_split_under_notion_limit():
    p = _props(_clip(content="가" * 4500)).properties
    chunks = p["Title"]["title"]
    assert len(chunks) == 3 and all(len(t["text"]["content"]) <= 2000 for t in chunks)
