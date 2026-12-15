"""Kindle manager — the Mac app's main window since 2026-12 (GUI_UPDATE_PLAN.md).

Tabs: 서재 / 컬렉션 (체크 표 + 컬렉션별) / 클리핑 (킨들 TSV 보기, 읽기 전용) / 상태.
Device access is on-demand telnet: the user opens "텔넷 켜기 (15분)" on the Kindle when asked.
The old USB clipping tool lives under the 레거시 menu (kindle_gui.main_window.MainWindow).
"""
from __future__ import annotations

import html
import json
import threading
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QSize, Qt, QTimer
from PyQt6.QtGui import QIcon, QPixmap
from PyQt6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSizePolicy, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget,
)

from kindle import clippings_source as cs
from kindle import collection_plan as cp
from kindle.device_shell import telnet_open
from kindle_gui import device_link as dl
from kindle_gui.widgets import SortItem
from kindle_gui.workers import run_in_background

ASK_TELNET = "킨들 홈에서 「텔넷 켜기 (15분)」를 열어 주세요 — 열리면 자동으로 이어집니다."


def _fmt_size(n: int) -> str:
    return f"{n / 1048576:.1f} MB" if n >= 1048576 else f"{n / 1024:.0f} KB"


def _fmt_ts(ts: int) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d") if ts else ""


class ManagerWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Kindle 관리")
        self.resize(1200, 780)
        self.snapshot: dict = {"books": [], "collections": []}
        self.current_wc: dict = {}      # collections as read from the device
        self.work_wc: dict = {}         # edited copy
        self.clips: dict = {}           # asin -> {"title","author","clips"}
        self.cancel = threading.Event()
        self.busy = False
        self._legacy = None
        self._icons: dict = {}

        self._build_menu()
        self._build_ui()
        snap = dl.load_cached_snapshot()
        if snap:
            self._set_snapshot(snap, cached=True)
        else:
            self.status_snap.setText("서재: 아직 읽지 않음 — 「킨들에서 새로고침」")
        self._load_clippings(refresh=False)
        self.tel_timer = QTimer(self, interval=5000, timeout=self._poll_telnet)
        self.tel_timer.start()
        self._poll_telnet()

    # ------------------------------------------------------------------ layout
    def _build_menu(self) -> None:
        tools = self.menuBar().addMenu("도구")
        tools.addAction("백업에서 컬렉션 되돌리기…", self._restore_backup)
        legacy = self.menuBar().addMenu("레거시")
        legacy.addAction("USB 클리핑 도구 (구버전) 열기", self._open_legacy)

    def _build_ui(self) -> None:
        root = QWidget()
        lay = QVBoxLayout(root)
        bar = QHBoxLayout()
        self.status_tel = QLabel("텔넷: 확인 중")
        self.status_snap = QLabel("")
        self.btn_refresh = QPushButton("킨들에서 새로고침", clicked=self._refresh_device)
        self.btn_apply = QPushButton("킨들에 적용", clicked=self._apply)
        self.btn_revert = QPushButton("변경 취소", clicked=self._revert)
        self.btn_cancel = QPushButton("대기 취소", clicked=lambda: self.cancel.set())
        self.btn_cancel.setVisible(False)
        self.chk_close = QCheckBox("작업 후 텔넷 닫기")
        self.chk_close.setChecked(True)
        for w in (self.status_tel, self.status_snap):
            bar.addWidget(w)
        bar.addStretch(1)
        for w in (self.chk_close, self.btn_refresh, self.btn_revert, self.btn_apply, self.btn_cancel):
            bar.addWidget(w)
        lay.addLayout(bar)
        self.banner = QLabel("")
        self.banner.setStyleSheet("background:#fff3cd;padding:6px;border-radius:4px;")
        self.banner.setVisible(False)
        lay.addWidget(self.banner)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_library(), "서재")
        self.tabs.addTab(self._build_collections(), "컬렉션")
        self.tabs.addTab(self._build_clippings(), "클리핑 (킨들 TSV 보기)")
        self.tabs.addTab(self._build_status(), "상태")
        lay.addWidget(self.tabs)
        self.setCentralWidget(root)
        self._update_pending()

    def _build_library(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.lib_search = QLineEdit(placeholderText="제목·저자·컬렉션 검색")
        self.lib_search.textChanged.connect(self._fill_library)
        self.lib_dict = QCheckBox("사전 표시")
        self.lib_dict.toggled.connect(self._fill_library)
        self.lib_count = QLabel("")
        top.addWidget(self.lib_search, 1)
        top.addWidget(self.lib_dict)
        top.addWidget(self.lib_count)
        v.addLayout(top)
        self.lib_table = QTableWidget(0, 7)
        self.lib_table.setHorizontalHeaderLabels(["제목", "저자", "형식", "컬렉션", "클리핑", "마지막 열람", "크기"])
        self.lib_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.lib_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.lib_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.lib_table.setSortingEnabled(True)
        self.lib_table.cellDoubleClicked.connect(self._library_open_clips)
        self.lib_table.setIconSize(QSize(*self.ICON))
        self.lib_table.verticalHeader().setDefaultSectionSize(self.ICON[1] + 6)
        self.lib_table.itemSelectionChanged.connect(self._show_book_detail)
        detail = QWidget()
        dv = QVBoxLayout(detail)
        self.det_cover = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.det_cover.setMinimumSize(240, 330)
        self.det_info = QLabel(wordWrap=True, alignment=Qt.AlignmentFlag.AlignTop)
        self.det_info.setTextFormat(Qt.TextFormat.RichText)
        dv.addWidget(self.det_cover)
        dv.addWidget(self.det_info, 1)
        split = QSplitter()
        split.addWidget(self.lib_table)
        split.addWidget(detail)
        split.setSizes([880, 300])
        v.addWidget(split, 1)
        return w

    def _build_collections(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        self.col_note = QLabel("")
        v.addWidget(self.col_note)
        sub = QTabWidget()
        # (가) matrix
        mw = QWidget()
        mv = QVBoxLayout(mw)
        mtop = QHBoxLayout()
        self.mx_search = QLineEdit(placeholderText="책 검색")
        self.mx_search.textChanged.connect(self._fill_matrix)
        self.mx_only = QCheckBox("컬렉션에 든 책만")
        self.mx_only.toggled.connect(self._fill_matrix)
        self.mx_sort = QComboBox()
        self.mx_sort.addItems(list(self.MX_SORTS))
        self.mx_sort.currentTextChanged.connect(lambda _t: self._set_mx_sort(None))
        self.mx_rev = QCheckBox("역순")
        self.mx_rev.toggled.connect(self._fill_matrix)
        self.mx_by_col = None  # collection uuid when sorted by a collection column (header click)
        mtop.addWidget(self.mx_search, 1)
        mtop.addWidget(self.mx_only)
        mtop.addWidget(QLabel("정렬"))
        mtop.addWidget(self.mx_sort)
        mtop.addWidget(self.mx_rev)
        mtop.addWidget(QPushButton("새 컬렉션", clicked=self._new_collection))
        mv.addLayout(mtop)
        self.mx = QTableWidget()
        self.mx.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.mx.setIconSize(QSize(*self.ICON))
        self.mx.verticalHeader().setDefaultSectionSize(self.ICON[1] + 6)
        self.mx.horizontalHeader().setSectionsClickable(True)
        self.mx.horizontalHeader().sectionClicked.connect(self._mx_header_clicked)
        self.mx.itemChanged.connect(self._matrix_toggled)
        mv.addWidget(self.mx)
        sub.addTab(mw, "표 보기")
        # (나) per collection
        pw = QWidget()
        ph = QHBoxLayout(pw)
        left = QVBoxLayout()
        self.pc_list = QListWidget()
        self.pc_list.currentRowChanged.connect(lambda _r: self._fill_percol())
        left.addWidget(QLabel("컬렉션"))
        left.addWidget(self.pc_list)
        for text, fn in (("새 컬렉션", self._new_collection), ("이름 바꾸기", self._rename_collection),
                         ("삭제", self._delete_collection)):
            left.addWidget(QPushButton(text, clicked=fn))
        right = QVBoxLayout()
        self.pc_title = QLabel("")
        right.addWidget(self.pc_title)
        self.pc_members = QListWidget()
        self.pc_members.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        right.addWidget(self.pc_members, 2)
        right.addWidget(QPushButton("선택한 책 빼기 ↓", clicked=self._percol_remove))
        srow = QHBoxLayout()
        self.pc_search = QLineEdit(placeholderText="넣을 책 검색")
        self.pc_search.textChanged.connect(self._fill_percol)
        srow.addWidget(self.pc_search)
        right.addLayout(srow)
        self.pc_candidates = QListWidget()
        self.pc_candidates.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        right.addWidget(self.pc_candidates, 3)
        right.addWidget(QPushButton("선택한 책 넣기 ↑", clicked=self._percol_add))
        ph.addLayout(left, 1)
        ph.addLayout(right, 3)
        sub.addTab(pw, "컬렉션별 보기")
        v.addWidget(sub)
        return w

    def _build_clippings(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        top = QHBoxLayout()
        self.cl_note = QLabel("")
        self.cl_note.setWordWrap(True)
        self.cl_search = QLineEdit(placeholderText="하이라이트·메모 검색")
        self.cl_search.textChanged.connect(self._fill_clip_books)
        self.cl_bookmarks = QCheckBox("북마크 표시")
        self.cl_bookmarks.toggled.connect(self._fill_clip_books)
        top.addWidget(self.cl_search, 1)
        top.addWidget(self.cl_bookmarks)
        top.addWidget(QPushButton("GitHub에서 새로고침", clicked=lambda: self._load_clippings(refresh=True)))
        v.addLayout(top)
        self.cl_note.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        v.addWidget(self.cl_note)
        split = QSplitter()
        self.cl_books = QListWidget()
        self.cl_books.currentItemChanged.connect(lambda *_: self._show_clips())
        self.cl_view = QTextBrowser()
        split.addWidget(self.cl_books)
        split.addWidget(self.cl_view)
        split.setSizes([320, 880])
        v.addWidget(split, 1)
        return w

    def _build_status(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        row = QHBoxLayout()
        row.addWidget(QPushButton("파이프라인 상태 (GitHub)", clicked=self._pipeline_status))
        row.addWidget(QPushButton("킨들 데몬 상태 읽기 (텔넷)", clicked=self._device_status))
        row.addStretch(1)
        v.addLayout(row)
        self.st_view = QTextBrowser()
        v.addWidget(self.st_view)
        return w

    # ------------------------------------------------------------------ data
    def _books(self) -> list[dict]:
        return [b for b in self.snapshot.get("books", []) if self.lib_dict.isChecked() or not b.get("is_dictionary")]

    def _titles(self) -> dict:
        return {b["uuid"]: b["title"] for b in self.snapshot.get("books", [])}

    def _set_snapshot(self, snap: dict, cached: bool = False) -> None:
        self.snapshot = snap
        self._icons = {}
        self.current_wc = cp.working_copy(snap)
        self.work_wc = cp.working_copy(snap)
        src = "캐시" if cached else "킨들"
        n = len([b for b in snap.get("books", []) if not b.get("is_dictionary")])
        covers = sum(1 for b in snap.get("books", []) if dl.cover_path(b.get("cde_key", "")))
        self.status_snap.setText(f"서재 {n}권 · 컬렉션 {len(self.current_wc)}개 · 표지 {covers} · "
                                 f"{snap.get('taken_at', '')} ({src})")
        self._refresh_all_views()

    def _refresh_all_views(self) -> None:
        self._fill_library()
        self._fill_matrix()
        self._fill_pc_list()
        self._update_pending()

    def _member_cols(self) -> dict:
        """book uuid -> [collection titles] from the *edited* copy."""
        out: dict = {}
        for u, c in self.work_wc.items():
            for m in c["members"]:
                out.setdefault(m, []).append(c["title"])
        return out

    # ------------------------------------------------------------------ covers
    ICON = (30, 42)

    def _icon(self, key: str):
        if key in self._icons:
            return self._icons[key]
        p = dl.cover_path(key) if key else None
        icon = None
        if p:
            pm = QPixmap(str(p))
            if not pm.isNull():
                icon = QIcon(pm.scaled(QSize(*self.ICON), Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation))
        self._icons[key] = icon
        return icon

    def _show_book_detail(self) -> None:
        rows = self.lib_table.selectionModel().selectedRows() if self.lib_table.selectionModel() else []
        if not rows:
            return
        it = self.lib_table.item(rows[0].row(), 0)
        uuid = it.data(Qt.ItemDataRole.UserRole + 1)
        b = next((x for x in self.snapshot.get("books", []) if x["uuid"] == uuid), None)
        if not b:
            return
        self._set_detail_cover(b)
        cols = ", ".join(sorted(self._member_cols().get(b["uuid"], []))) or "—"
        n = sum(1 for c in self.clips.get(b["cde_key"], {}).get("clips", []) if c.get("type") != "BOOKMARK")
        self.det_info.setText(
            f"<h3>{html.escape(b['title'])}</h3><p>{html.escape(', '.join(b['authors']) or '저자 정보 없음')}</p>"
            f"<p><b>컬렉션</b>: {html.escape(cols)}<br><b>클리핑</b>: {n}건 (더블클릭하면 클리핑 탭)<br>"
            f"<b>형식</b>: {html.escape(Path(b['location']).suffix.lstrip('.'))} · {html.escape(b['cde_type'])} · "
            f"{_fmt_size(b['size'])}<br><b>마지막 열람</b>: {_fmt_ts(b['last_access']) or '—'}<br>"
            f"<span style='color:#888'>{html.escape(b['location'])}</span></p>")

    def _set_detail_cover(self, b: dict) -> None:
        p = dl.cover_path(b["cde_key"])
        if p:
            pm = QPixmap(str(p))
            self.det_cover.setPixmap(pm.scaled(QSize(240, 330), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))
            return
        self.det_cover.setText("표지 없음\n(온라인에서 찾는 중…)")
        want = b["uuid"]

        def done(path):
            sel = self.lib_table.selectionModel().selectedRows()
            if not sel or self.lib_table.item(sel[0].row(), 0).data(Qt.ItemDataRole.UserRole + 1) != want:
                return
            if path:
                self._icons.pop(b["cde_key"], None)
                self._set_detail_cover(b)
            else:
                self.det_cover.setText("표지 없음")
        run_in_background(dl.online_cover, b, on_done=done, on_error=lambda _e: self.det_cover.setText("표지 없음"))

    # ------------------------------------------------------------------ library tab
    def _fill_library(self) -> None:
        q = self.lib_search.text().strip().lower()
        cols = self._member_cols()
        rows = []
        for b in self._books():
            cnames = ", ".join(sorted(cols.get(b["uuid"], [])))
            hay = f"{b['title']} {' '.join(b['authors'])} {cnames}".lower()
            if q and q not in hay:
                continue
            rows.append((b, cnames))
        t = self.lib_table
        t.setSortingEnabled(False)
        t.setRowCount(len(rows))
        for i, (b, cnames) in enumerate(rows):
            nclips = sum(1 for c in self.clips.get(b["cde_key"], {}).get("clips", []) if c.get("type") != "BOOKMARK")
            ext = Path(b["location"]).suffix.lstrip(".").lower()
            vals = [
                QTableWidgetItem(b["title"]), QTableWidgetItem(", ".join(b["authors"])), QTableWidgetItem(ext),
                QTableWidgetItem(cnames), SortItem(str(nclips) if nclips else "", nclips),
                SortItem(_fmt_ts(b["last_access"]), b["last_access"]), SortItem(_fmt_size(b["size"]), b["size"]),
            ]
            vals[0].setData(Qt.ItemDataRole.UserRole, b["cde_key"])
            vals[0].setData(Qt.ItemDataRole.UserRole + 1, b["uuid"])
            icon = self._icon(b["cde_key"])
            if icon:
                vals[0].setIcon(icon)
            for j, it in enumerate(vals):
                t.setItem(i, j, it)
        t.setSortingEnabled(True)
        self.lib_count.setText(f"{len(rows)}권")

    def _library_open_clips(self, row: int, _col: int) -> None:
        key = self.lib_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        if key in self.clips:
            self.tabs.setCurrentIndex(2)
            for i in range(self.cl_books.count()):
                if self.cl_books.item(i).data(Qt.ItemDataRole.UserRole) == key:
                    self.cl_books.setCurrentRow(i)
                    break

    # ------------------------------------------------------------------ collections: shared
    def _col_order(self) -> list[str]:
        return sorted(self.work_wc, key=lambda u: self.work_wc[u]["title"].lower())

    def _changed(self, u: str) -> bool:
        cur = self.current_wc.get(u)
        return cur is None or cur != self.work_wc[u]

    def _update_pending(self) -> None:
        p = cp.plan(self.current_wc, self.work_wc)
        n = len(p.creates) + len(p.renames) + len(p.updates) + len(p.deletes)
        self.btn_apply.setText(f"킨들에 적용 ({n})" if n else "킨들에 적용")
        self.btn_apply.setEnabled(n > 0 and not self.busy)
        self.btn_revert.setEnabled(n > 0 and not self.busy)
        books_on = {b["uuid"] for b in self.snapshot.get("books", [])}
        cloud = sum(1 for c in self.work_wc.values() for m in c["members"] if m not in books_on)
        self.col_note.setText(f"킨들에 없는 책(클라우드) {cloud}건은 화면에 안 보이지만 컬렉션에 그대로 유지됩니다."
                              if cloud else "")

    def _after_edit(self) -> None:
        self._fill_library()
        self._fill_matrix()
        self._fill_pc_list(keep=True)
        self._update_pending()

    def _new_collection(self) -> None:
        name, ok = QInputDialog.getText(self, "새 컬렉션", "이름:")
        if ok and name.strip():
            if any(c["title"] == name.strip() for c in self.work_wc.values()):
                QMessageBox.warning(self, "새 컬렉션", "같은 이름의 컬렉션이 이미 있습니다.")
                return
            cp.new_collection(self.work_wc, name.strip())
            self._after_edit()

    def _selected_col(self) -> str | None:
        it = self.pc_list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def _rename_collection(self) -> None:
        u = self._selected_col()
        if not u:
            return
        name, ok = QInputDialog.getText(self, "이름 바꾸기", "새 이름:", text=self.work_wc[u]["title"])
        if ok and name.strip():
            self.work_wc[u]["title"] = name.strip()
            self._after_edit()

    def _delete_collection(self) -> None:
        u = self._selected_col()
        if not u:
            return
        t = self.work_wc[u]["title"]
        if QMessageBox.question(self, "삭제", f"「{t}」 컬렉션을 삭제할까요? (책은 지워지지 않습니다)") \
                == QMessageBox.StandardButton.Yes:
            del self.work_wc[u]
            self._after_edit()

    # ------------------------------------------------------------------ collections: matrix
    def _fill_matrix(self) -> None:
        q = self.mx_search.text().strip().lower()
        order = self._col_order()
        books = [b for b in self.snapshot.get("books", []) if not b.get("is_dictionary")]
        if self.mx_only.isChecked():
            members = {m for c in self.work_wc.values() for m in c["members"]}
            books = [b for b in books if b["uuid"] in members]
        if q:
            books = [b for b in books if q in f"{b['title']} {' '.join(b['authors'])}".lower()]
        books = self._sort_matrix_books(books)
        t = self.mx
        t.blockSignals(True)
        t.clear()
        t.setRowCount(len(books))
        t.setColumnCount(self.MX_FIXED + len(order))
        t.setHorizontalHeaderLabels(["책", "저자"] + [self._mx_col_label(u) for u in order])
        for i, b in enumerate(books):
            it = QTableWidgetItem(b["title"])
            it.setData(Qt.ItemDataRole.UserRole, b["uuid"])
            icon = self._icon(b["cde_key"])
            if icon:
                it.setIcon(icon)
            t.setItem(i, 0, it)
            t.setItem(i, 1, QTableWidgetItem(", ".join(b["authors"])))
            for j, u in enumerate(order, start=self.MX_FIXED):
                c = QTableWidgetItem()
                c.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
                c.setCheckState(Qt.CheckState.Checked if b["uuid"] in self.work_wc[u]["members"]
                                else Qt.CheckState.Unchecked)
                c.setData(Qt.ItemDataRole.UserRole, u)
                t.setItem(i, j, c)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        t.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        t.setColumnWidth(1, 150)
        t.blockSignals(False)

    MX_FIXED = 2  # 책, 저자 — collection columns start here
    MX_SORTS = {
        "제목": lambda b, wc: (b["title"].lower(),),
        "저자": lambda b, wc: ((b["authors"][0].lower() if b["authors"] else "\uffff"), b["title"].lower()),
        "최근 열람": lambda b, wc: (-b.get("last_access", 0), b["title"].lower()),
        "컬렉션 수": lambda b, wc: (-sum(b["uuid"] in c["members"] for c in wc.values()), b["title"].lower()),
    }

    def _sort_matrix_books(self, books: list[dict]) -> list[dict]:
        if self.mx_by_col and self.mx_by_col in self.work_wc:
            members = self.work_wc[self.mx_by_col]["members"]
            key = lambda b: (b["uuid"] not in members, b["title"].lower())   # checked first
        else:
            fn = self.MX_SORTS.get(self.mx_sort.currentText(), self.MX_SORTS["제목"])
            key = lambda b: fn(b, self.work_wc)
        return sorted(books, key=key, reverse=self.mx_rev.isChecked())

    def _mx_col_label(self, u: str) -> str:
        mark = " ▲" if self.mx_by_col == u else ""
        return self.work_wc[u]["title"] + (" *" if self._changed(u) else "") + mark

    def _set_mx_sort(self, col_uuid) -> None:
        self.mx_by_col = col_uuid
        self._fill_matrix()

    def _mx_header_clicked(self, section: int) -> None:
        order = self._col_order()
        if section >= self.MX_FIXED:
            u = order[section - self.MX_FIXED]
            if self.mx_by_col == u:
                self.mx_rev.setChecked(not self.mx_rev.isChecked())   # second click flips
            self._set_mx_sort(u)
            return
        name = "제목" if section == 0 else "저자"
        if self.mx_by_col is None and self.mx_sort.currentText() == name:
            self.mx_rev.setChecked(not self.mx_rev.isChecked())
        else:
            self.mx_by_col = None
            self.mx_sort.setCurrentText(name)   # triggers refill via _set_mx_sort(None)
            self._fill_matrix()

    def _matrix_toggled(self, item: QTableWidgetItem) -> None:
        if item.column() < self.MX_FIXED:
            return
        u = item.data(Qt.ItemDataRole.UserRole)
        book = self.mx.item(item.row(), 0).data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            cp.add_member(self.work_wc, u, book)
        else:
            cp.remove_member(self.work_wc, u, book)
        self._fill_library()
        self._fill_pc_list(keep=True)
        self._update_pending()
        hdr = self.mx.horizontalHeaderItem(item.column())
        if hdr:
            hdr.setText(self._mx_col_label(u))

    # ------------------------------------------------------------------ collections: per collection
    def _fill_pc_list(self, keep: bool = False) -> None:
        sel = self._selected_col() if keep else None
        books_on = {b["uuid"] for b in self.snapshot.get("books", [])}
        self.pc_list.blockSignals(True)
        self.pc_list.clear()
        for u in self._col_order():
            c = self.work_wc[u]
            on = sum(1 for m in c["members"] if m in books_on)
            it = QListWidgetItem(f"{c['title']}{' *' if self._changed(u) else ''}  ({on}"
                                 + (f"+클라우드 {len(c['members']) - on}" if len(c["members"]) > on else "") + ")")
            it.setData(Qt.ItemDataRole.UserRole, u)
            self.pc_list.addItem(it)
            if u == sel:
                self.pc_list.setCurrentItem(it)
        self.pc_list.blockSignals(False)
        if self.pc_list.currentRow() < 0 and self.pc_list.count():
            self.pc_list.setCurrentRow(0)
        self._fill_percol()

    def _fill_percol(self) -> None:
        u = self._selected_col()
        self.pc_members.clear()
        self.pc_candidates.clear()
        if not u:
            self.pc_title.setText("")
            return
        c = self.work_wc[u]
        by = {b["uuid"]: b for b in self.snapshot.get("books", [])}
        self.pc_title.setText(f"「{c['title']}」의 책")
        for m in c["members"]:
            if m in by:
                it = QListWidgetItem(by[m]["title"])
                it.setData(Qt.ItemDataRole.UserRole, m)
                self.pc_members.addItem(it)
        q = self.pc_search.text().strip().lower()
        cand = [b for b in self.snapshot.get("books", []) if not b.get("is_dictionary") and b["uuid"] not in c["members"]]
        if q:
            cand = [b for b in cand if q in f"{b['title']} {' '.join(b['authors'])}".lower()]
        for b in sorted(cand, key=lambda b: b["title"]):
            it = QListWidgetItem(f"{b['title']} — {', '.join(b['authors'])}")
            it.setData(Qt.ItemDataRole.UserRole, b["uuid"])
            self.pc_candidates.addItem(it)

    def _percol_add(self) -> None:
        u = self._selected_col()
        if u:
            for it in self.pc_candidates.selectedItems():
                cp.add_member(self.work_wc, u, it.data(Qt.ItemDataRole.UserRole))
            self._after_edit()

    def _percol_remove(self) -> None:
        u = self._selected_col()
        if u:
            for it in self.pc_members.selectedItems():
                cp.remove_member(self.work_wc, u, it.data(Qt.ItemDataRole.UserRole))
            self._after_edit()

    def _revert(self) -> None:
        self.work_wc = cp.working_copy(self.snapshot)
        self._after_edit()

    # ------------------------------------------------------------------ device actions
    def _poll_telnet(self) -> None:
        run_in_background(telnet_open, on_done=lambda ok: self.status_tel.setText(
            "텔넷: 열림" if ok else "텔넷: 닫힘"))

    def _set_busy(self, busy: bool, msg: str = "") -> None:
        self.busy = busy
        self.btn_refresh.setEnabled(not busy)
        self.btn_cancel.setVisible(busy and msg == ASK_TELNET)
        self.banner.setText(msg)
        self.banner.setVisible(bool(msg))
        self._update_pending()

    def _with_telnet(self, then) -> None:
        """Ensure telnet is open (asking the user if needed), then call then()."""
        self.cancel.clear()
        self._set_busy(True, ASK_TELNET)

        def done(ok):
            if ok:
                self._set_busy(True, "킨들과 통신 중…")
                then()
            else:
                self._set_busy(False, "")
        run_in_background(dl.wait_for_telnet, self.cancel, on_done=done, on_error=self._fail)

    def _fail(self, err: str) -> None:
        self._set_busy(False, "")
        QMessageBox.critical(self, "킨들 작업 실패", err)

    def _refresh_device(self) -> None:
        def go():
            run_in_background(dl.read_snapshot, self.chk_close.isChecked(),
                              on_done=lambda s: (self._set_busy(False, ""), self._set_snapshot(s)),
                              on_error=self._fail)
        if self._has_pending() and QMessageBox.question(
                self, "새로고침", "적용하지 않은 변경이 있습니다. 버리고 킨들에서 다시 읽을까요?") \
                != QMessageBox.StandardButton.Yes:
            return
        self._with_telnet(go)

    def _has_pending(self) -> bool:
        return not cp.plan(self.current_wc, self.work_wc).empty

    def _apply(self, desired: dict | None = None) -> None:
        desired = desired if isinstance(desired, dict) else self.work_wc
        p = cp.plan(self.current_wc, desired)
        if p.empty:
            return
        lines = cp.summarize(p, self._titles(), self.current_wc)
        box = QMessageBox(self)
        box.setWindowTitle("킨들에 적용")
        box.setText(f"다음 {len(lines)}건을 킨들에 적용합니다. 적용 전 현재 컬렉션을 백업합니다.")
        box.setDetailedText("\n".join(lines))
        box.setInformativeText("\n".join(lines[:8]) + ("\n…" if len(lines) > 8 else ""))
        box.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        if box.exec() != QMessageBox.StandardButton.Ok:
            return
        current, want = json.loads(json.dumps(self.current_wc)), json.loads(json.dumps(desired))

        def go():
            run_in_background(dl.apply_plan, current, want, self.chk_close.isChecked(),
                              on_done=self._applied, on_error=self._fail)
        self._with_telnet(go)

    def _applied(self, res: dict) -> None:
        self._set_busy(False, "")
        self._set_snapshot(res["snapshot"])
        if res["status"] == "stale":
            QMessageBox.warning(self, "적용 취소", "그사이 킨들에서 컬렉션이 바뀌었습니다. 최신 상태로 다시 읽었으니 "
                                "변경을 다시 해 주세요(아무것도 적용하지 않았습니다).")
            return
        msg = [f"백업: {res['backup']}"]
        if res["error"]:
            msg.insert(0, f"⚠ {res['batches_done']}단계까지 적용 후 킨들이 거부했습니다: {res['error']}")
        if res["issues"]:
            msg.append("⚠ 적용 결과가 기대와 다릅니다:\n- " + "\n- ".join(res["issues"]))
        else:
            msg.insert(0, "킨들에 적용했고, 다시 읽어 확인까지 마쳤습니다.")
        (QMessageBox.warning if (res["error"] or res["issues"]) else QMessageBox.information)(
            self, "적용 결과", "\n\n".join(msg))

    def _restore_backup(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "컬렉션 백업 선택", str(dl.BACKUP_DIR), "JSON (*.json)")
        if not path:
            return
        backup = json.loads(Path(path).read_text(encoding="utf-8"))
        want = cp.working_copy(backup)
        # collections deleted since the backup come back as new ones (fresh uuid)
        desired = {u: c for u, c in want.items() if u in self.current_wc}
        for u, c in want.items():
            if u not in self.current_wc:
                desired[f"new:{u}"] = c
        self._apply(desired)

    def _open_legacy(self) -> None:
        from kindle_gui.main_window import MainWindow
        self._legacy = MainWindow(kindle_root=None)
        self._legacy.show()

    # ------------------------------------------------------------------ clippings tab
    def _load_clippings(self, refresh: bool) -> None:
        def done(res):
            rows, src = res
            self.clips = cs.by_book(rows)
            self.cl_note.setText(f"킨들 클리핑 {len(rows)}건 · {len(self.clips)}권 (출처: {src}). "
                                 "킨들 쪽 상류 데이터 보기입니다 — 정본은 Notion Clippings DB(종이책 포함, 차이 있을 수 있음).")
            self._fill_clip_books()
            self._fill_library()
        run_in_background(cs.fetch, refresh, on_done=done, on_error=lambda e: self.cl_note.setText(f"불러오기 실패: {e}"))

    def _fill_clip_books(self) -> None:
        q = self.cl_search.text().strip().lower()
        self.cl_books.blockSignals(True)
        self.cl_books.clear()
        for key, b in sorted(self.clips.items(), key=lambda kv: kv[1]["title"]):
            shown = [c for c in b["clips"] if self._clip_visible(c)]
            hits = [c for c in shown if not q or q in (c.get("text", "") + c.get("note", "")).lower()]
            if q and not hits and q not in b["title"].lower():
                continue
            it = QListWidgetItem(f"{b['title']}  ({len(hits)})")
            it.setData(Qt.ItemDataRole.UserRole, key)
            self.cl_books.addItem(it)
        self.cl_books.blockSignals(False)
        self._show_clips()

    def _clip_visible(self, c: dict) -> bool:
        return c.get("type") != "BOOKMARK" or self.cl_bookmarks.isChecked()

    def _show_clips(self) -> None:
        it = self.cl_books.currentItem()
        if not it:
            self.cl_view.setHtml("")
            return
        b = self.clips[it.data(Qt.ItemDataRole.UserRole)]
        q = self.cl_search.text().strip().lower()
        parts = [f"<h2>{html.escape(b['title'])}</h2><p style='color:#666'>{html.escape(b['author'])}</p>"]
        for c in b["clips"]:
            if not self._clip_visible(c):
                continue
            text, note = c.get("text", ""), c.get("note", "")
            if q and q not in (text + note).lower():
                continue
            kind = {"BOOKMARK": "📑 북마크", "NOTE": "✎ 메모"}.get(c.get("type", ""), "")
            meta = " · ".join(x for x in (kind, f"p{c['page']}" if c.get("page") else "", c.get("chapter", ""),
                                          c.get("created_iso", ""), c.get("color", "")) if x)
            body = html.escape(text).replace("\n", "<br>")
            parts.append(f"<p style='color:#888;margin-bottom:0'>{html.escape(meta)}</p>")
            if body:
                parts.append(f"<blockquote style='margin-top:2px'>{body}</blockquote>")
            if note:
                parts.append(f"<p style='color:#a05a00'>✎ {html.escape(note)}</p>")
        self.cl_view.setHtml("".join(parts))

    # ------------------------------------------------------------------ status tab
    def _pipeline_status(self) -> None:
        def work():
            return cs.last_upload(), cs.last_actions()

        def done(res):
            up, runs = res
            lines = [f"<b>킨들 → GitHub 마지막 업로드</b>: {html.escape(up or '확인 실패')}", "<b>GitHub Actions (Notion 반영)</b>:"]
            for r in runs:
                lines.append(f"&nbsp;&nbsp;{html.escape(r.get('createdAt', ''))} — {html.escape(str(r.get('conclusion') or r.get('status')))}"
                             f" — {html.escape(r.get('displayTitle', ''))}")
            lines.append(f"<b>서재 스냅샷</b>: {html.escape(self.snapshot.get('taken_at', '없음'))}")
            self.st_view.setHtml("<br>".join(lines))
        run_in_background(work, on_done=done, on_error=lambda e: self.st_view.setPlainText(e))

    def _device_status(self) -> None:
        def go():
            run_in_background(dl.device_status, self.chk_close.isChecked(),
                              on_done=lambda t: (self._set_busy(False, ""), self.st_view.setPlainText(t)),
                              on_error=self._fail)
        self._with_telnet(go)
