"""Offscreen smoke test of the Kindle manager window — editing in both collection views."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PyQt6.QtWidgets")
from PyQt6.QtCore import Qt  # noqa: E402

SNAP = {
    "taken_at": "2026-12-14 20:00:00",
    "books": [
        {"uuid": "b1", "cde_key": "K1", "cde_type": "PDOC", "location": "/mnt/us/documents/a.kfx", "title": "가 책",
         "authors": ["저자1"], "last_access": 1700000000, "size": 2_000_000, "is_dictionary": False},
        {"uuid": "b2", "cde_key": "K2", "cde_type": "PDOC", "location": "/mnt/us/documents/b.kfx", "title": "나 책",
         "authors": ["저자2"], "last_access": 0, "size": 500_000, "is_dictionary": False},
        {"uuid": "d1", "cde_key": "D", "cde_type": "EBOK", "location": "/mnt/us/documents/dictionaries/d.azw",
         "title": "사전", "authors": [], "last_access": 0, "size": 1, "is_dictionary": True},
    ],
    "collections": [
        {"uuid": "C1", "title": "Reading", "members": [{"uuid": "b1", "present": True},
                                                       {"uuid": "cloud1", "present": False}]},
    ],
}


@pytest.fixture
def win(tmp_path, monkeypatch):
    from kindle import clippings_source as cs
    from kindle_gui import device_link as dl
    monkeypatch.setattr(dl, "SNAPSHOT_CACHE", tmp_path / "snap.json")
    monkeypatch.setattr(cs, "CACHE", tmp_path / "clips.tsv")
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    from kindle_gui import manager_window as mw

    def run_now(fn, *args, on_done=None, on_error=None, **kw):   # no threads in tests
        try:
            res = fn(*args, **kw)
        except Exception as e:  # pragma: no cover
            if on_error:
                on_error(str(e))
            return
        if on_done:
            on_done(res)

    monkeypatch.setattr(mw, "run_in_background", run_now)
    monkeypatch.setattr(mw, "telnet_open", lambda *a, **k: False)
    w = mw.ManagerWindow()
    w.tel_timer.stop()
    w._set_snapshot(dict(SNAP))
    yield w
    w.close()
    app.processEvents()


def test_library_hides_dictionaries_and_shows_collections(win):
    assert win.lib_table.rowCount() == 2
    titles = {win.lib_table.item(r, 0).text(): win.lib_table.item(r, 3).text() for r in range(2)}
    assert titles["가 책"] == "Reading"
    assert "킨들에 없는 책(클라우드) 1건" in win.col_note.text()


def test_matrix_toggle_creates_pending_update(win):
    # row for "나 책", Reading column
    row = next(r for r in range(win.mx.rowCount()) if win.mx.item(r, 0).text() == "나 책")
    win.mx.item(row, win.MX_FIXED).setCheckState(Qt.CheckState.Checked)
    assert win.work_wc["C1"]["members"] == ["b1", "cloud1", "b2"]
    assert win.btn_apply.text() == "킨들에 적용 (1)"


def test_per_collection_remove_keeps_cloud_member(win):
    win.pc_list.setCurrentRow(0)
    win.pc_members.item(0).setSelected(True)       # "가 책"
    win._percol_remove()
    assert win.work_wc["C1"]["members"] == ["cloud1"]


def test_new_collection_and_add_via_candidates(win, monkeypatch):
    monkeypatch.setattr(QtWidgets.QInputDialog, "getText", staticmethod(lambda *a, **k: ("시집", True)))
    win._new_collection()
    keys = [k for k in win.work_wc if k.startswith("new:")]
    assert len(keys) == 1
    for i in range(win.pc_list.count()):
        if win.pc_list.item(i).data(Qt.ItemDataRole.UserRole) == keys[0]:
            win.pc_list.setCurrentRow(i)
    assert win.pc_candidates.count() == 2               # both books, no dictionary
    win.pc_candidates.item(0).setSelected(True)
    win._percol_add()
    assert len(win.work_wc[keys[0]]["members"]) == 1
    assert win.btn_apply.text() == "킨들에 적용 (1)"
    win._revert()
    assert not any(k.startswith("new:") for k in win.work_wc)


def test_matrix_sorting(win):
    titles = lambda: [win.mx.item(r, 0).text() for r in range(win.mx.rowCount())]
    assert titles() == ["가 책", "나 책"]                    # default: title
    win.mx_rev.setChecked(True)
    assert titles() == ["나 책", "가 책"]
    win.mx_rev.setChecked(False)
    win.mx_sort.setCurrentText("최근 열람")
    assert titles() == ["가 책", "나 책"]                    # 가 책 opened, 나 책 never
    win._mx_header_clicked(win.MX_FIXED)                     # Reading column: members first
    assert titles()[0] == "가 책" and "▲" in win.mx.horizontalHeaderItem(win.MX_FIXED).text()
    win._mx_header_clicked(1)                                # 저자 column
    assert win.mx_by_col is None and win.mx_sort.currentText() == "저자"
    assert win.mx.item(0, 1).text() == "저자1"


def test_cover_icon_and_detail_from_cache(win, tmp_path, monkeypatch):
    from PyQt6.QtGui import QColor, QImage
    from kindle_gui import device_link as dl
    covers = tmp_path / "covers"
    covers.mkdir()
    img = QImage(60, 84, QImage.Format.Format_RGB32)
    img.fill(QColor("darkgreen"))
    img.save(str(covers / "K1.jpg"))
    monkeypatch.setattr(dl, "COVER_DIR", covers)
    win._set_snapshot(dict(SNAP))
    row = next(r for r in range(win.lib_table.rowCount()) if win.lib_table.item(r, 0).text() == "가 책")
    assert not win.lib_table.item(row, 0).icon().isNull()          # cached Kindle thumbnail shown
    win.lib_table.selectRow(row)
    assert win.det_cover.pixmap() is not None and not win.det_cover.pixmap().isNull()
    assert "Reading" in win.det_info.text()
    assert "표지 1" in win.status_snap.text()
