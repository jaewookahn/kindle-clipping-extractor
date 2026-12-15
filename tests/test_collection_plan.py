"""Collection editing logic — must never drop cloud-only members (members list is replaced wholesale)."""
from kindle import collection_plan as cp
from kindle.clippings_source import by_book, parse_tsv

SNAP = {
    "books": [],
    "collections": [
        {"uuid": "C1", "title": "Reading", "members": [
            {"uuid": "b1", "present": True}, {"uuid": "cloud1", "present": False}, {"uuid": "b2", "present": True}]},
        {"uuid": "C2", "title": "History", "members": [{"uuid": "b3", "present": True}]},
    ],
}


def fixed_uuid():
    n = iter(range(100))
    return lambda: f"U{next(n)}"


def test_no_change_no_commands():
    cur = cp.working_copy(SNAP)
    p = cp.plan(cur, cp.working_copy(SNAP))
    assert p.empty and cp.to_commands(p) == []


def test_add_and_remove_keep_cloud_member_and_order():
    cur = cp.working_copy(SNAP)
    wc = cp.working_copy(SNAP)
    cp.remove_member(wc, "C1", "b1")
    cp.add_member(wc, "C1", "b9")
    p = cp.plan(cur, wc)
    (u, full, added, removed), = p.updates
    assert u == "C1" and added == ["b9"] and removed == ["b1"]
    assert full == ["cloud1", "b2", "b9"]          # cloud-only member carried over, order kept
    cmds = cp.to_commands(p)
    assert cmds == [[{"update": {"type": "Collection", "uuid": "C1", "members": ["cloud1", "b2", "b9"]}}]]


def test_create_with_members_is_insert_then_update():
    cur = cp.working_copy(SNAP)
    wc = cp.working_copy(SNAP)
    k = cp.new_collection(wc, "  Poetry ")
    cp.add_member(wc, k, "b1")
    cp.add_member(wc, k, "b1")                    # duplicate ignored
    p = cp.plan(cur, wc, mint=fixed_uuid())
    assert p.creates == [("U0", "Poetry", ["b1"])]
    cmds = cp.to_commands(p, now=123)
    assert cmds[0][0]["insert"]["uuid"] == "U0" and cmds[0][0]["insert"]["titles"] == [{"display": "Poetry"}]
    assert cmds[1] == [{"update": {"type": "Collection", "uuid": "U0", "members": ["b1"]}}]


def test_empty_title_new_collection_is_skipped():
    cur = cp.working_copy(SNAP)
    wc = cp.working_copy(SNAP)
    cp.new_collection(wc, "   ")
    assert cp.plan(cur, wc).empty


def test_rename_and_delete_and_order_of_batches():
    cur = cp.working_copy(SNAP)
    wc = cp.working_copy(SNAP)
    wc["C1"]["title"] = "Now reading"
    del wc["C2"]
    cp.add_member(wc, "C1", "b3")
    p = cp.plan(cur, wc)
    cmds = cp.to_commands(p)
    kinds = [list(b[0].keys())[0] for b in cmds]
    assert kinds == ["update", "update", "update", "delete"]  # members, rename, empty C2, delete C2
    assert cmds[2] == [{"update": {"type": "Collection", "uuid": "C2", "members": []}}]
    assert cmds[3] == [{"delete": {"type": "Collection", "uuid": "C2"}}]   # typed delete only
    assert p.renames == [("C1", "Reading", "Now reading")]
    assert p.deletes == [("C2", "History")]


def test_desired_after_and_verify():
    cur = cp.working_copy(SNAP)
    wc = cp.working_copy(SNAP)
    cp.add_member(wc, "C2", "b1")
    p = cp.plan(cur, wc)
    exp = p.desired_after(cur)
    assert cp.verify(exp, exp) == []
    bad = cp.working_copy(SNAP)
    issues = cp.verify(bad, exp)
    assert len(issues) == 1 and "History" in issues[0]


def test_summary_lists_rename_and_delete():
    cur = cp.working_copy(SNAP)
    wc = cp.working_copy(SNAP)
    wc["C2"]["title"] = "Histories"
    del wc["C1"]
    lines = cp.summarize(cp.plan(cur, wc), {}, cur)
    assert any("이름 변경" in line and "Histories" in line for line in lines)
    assert any("삭제" in line and "책은 지워지지 않음" in line for line in lines)


def test_tsv_unescape_and_group():
    text = ("type\tasin\ttitle\tauthor\tpage\tkl_start\tkl_end\traw_start\traw_end\tchapter\tcreated_ms\tcreated_iso\tcolor\ttext\tnote\n"
            "HIGHLIGHT\tA1\t책\t저자\t3\t1\t2\t200\t210\t1장\t0\t2025-01-01\tyellow\t줄1\\n줄2\\ttab\\\\x\t\n"
            "NOTE\tA1\t책\t저자\t2\t1\t2\t100\t100\t1장\t0\t2025-01-01\t\t\t메모\n")
    rows = parse_tsv(text)
    assert rows[0]["text"] == "줄1\n줄2\ttab\\x"
    books = by_book(rows)
    assert [c["type"] for c in books["A1"]["clips"]] == ["NOTE", "HIGHLIGHT"]   # sorted by raw_start
