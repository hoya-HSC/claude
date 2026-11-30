"""메인 창."""
from __future__ import annotations

import html
import os
import threading
import time
import traceback

from PySide6.QtCore import QSettings, Qt, QThread, QUrl, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTextBrowser,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..core.compare import SIDES, Comparer, CompareResult, Node, node_status
from ..core.fsutil import default_cache_path, fmt_size, fmt_time, open_location
from ..core.models import (
    FOLDER_LABEL,
    LEVEL_LABEL,
    STATUS_LABEL,
    Cancelled,
    Level,
    MatchMode,
    Status,
)
from ..export.report import export_csv, export_html, summary_lines
from .tree_model import FILTERS, CompareFilter, CompareModel, NodeRole

SIDE_NAME = {"left": "왼쪽", "right": "오른쪽"}


class Worker(QThread):
    progress = Signal(str, int, int, str)
    done = Signal(object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self.fn = fn
        self.stop_event = threading.Event()
        self._last = 0.0

    def report(self, phase, done, total, detail):
        now = time.monotonic()
        if now - self._last >= 0.1 or (total and done >= total):
            self._last = now
            self.progress.emit(phase, done, total, detail)

    def run(self):
        try:
            self.done.emit(self.fn(self))
        except Cancelled:
            self.cancelled.emit()
        except Exception:  # noqa: BLE001 - 화면에 오류를 보여주기 위함
            self.failed.emit(traceback.format_exc())


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("폴더 비교 (읽기 전용 · 파일을 수정하지 않습니다)")
        self.resize(1300, 820)
        self.settings = QSettings("FolderCompare", "FolderCompare")
        self.result: CompareResult | None = None
        self.comparer: Comparer | None = None
        self.worker: Worker | None = None
        self._detail_node: Node | None = None
        self._build_ui()
        self._load_settings()

    # ---------------- UI ----------------
    def _build_ui(self):
        central = QWidget()
        lay = QVBoxLayout(central)

        self.left_edit, row_l = self._path_row("왼쪽 폴더")
        self.right_edit, row_r = self._path_row("오른쪽 폴더")
        swap = QPushButton("⇅ 좌우 바꾸기")
        swap.clicked.connect(self._swap)
        row_r.addWidget(swap)
        lay.addLayout(row_l)
        lay.addLayout(row_r)

        opt = QHBoxLayout()
        opt.addWidget(QLabel("매칭:"))
        self.rb_path = QRadioButton("같은 경로")
        self.rb_name = QRadioButton("어디서든 같은 이름")
        self.rb_path.setToolTip("양쪽에서 상대경로와 파일명이 모두 같은 파일끼리 비교")
        self.rb_name.setToolTip("폴더 위치와 상관없이 파일명이 같은 파일끼리 비교 (옮겨진 파일 찾기)")
        grp = QButtonGroup(self)
        grp.addButton(self.rb_path)
        grp.addButton(self.rb_name)
        self.rb_path.setChecked(True)
        opt.addWidget(self.rb_path)
        opt.addWidget(self.rb_name)
        opt.addSpacing(16)
        opt.addWidget(QLabel("검증:"))
        self.level_combo = QComboBox()
        for lv in Level:
            self.level_combo.addItem(LEVEL_LABEL[lv], lv.value)
        self.level_combo.setCurrentIndex(1)
        self.level_combo.setToolTip(
            "빠름: 파일을 읽지 않고 크기·수정일만 비교\n"
            "보통: 파일의 앞·중간·끝 일부를 읽어 비교 (추천)\n"
            "정밀: 파일 전체를 읽어 비교 (느림, 확정)"
        )
        opt.addWidget(self.level_combo)
        opt.addSpacing(16)
        self.cb_copies = QCheckBox("복사본 이름 묶기  예: a (1).jpg = a.jpg")
        opt.addWidget(self.cb_copies)
        opt.addStretch(1)
        self.btn_run = QPushButton("▶ 비교 시작")
        self.btn_run.setStyleSheet("font-weight:bold; padding:4px 16px")
        self.btn_run.clicked.connect(self._start_compare)
        self.btn_stop = QPushButton("■ 중지")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        opt.addWidget(self.btn_run)
        opt.addWidget(self.btn_stop)
        lay.addLayout(opt)

        prog = QHBoxLayout()
        self.progress = QProgressBar()
        self.progress.setTextVisible(True)
        self.progress.setValue(0)
        self.progress_label = QLabel("폴더를 지정하고 [비교 시작]을 누르세요.")
        self.progress_label.setMinimumWidth(500)
        prog.addWidget(self.progress, 1)
        prog.addWidget(self.progress_label, 2)
        lay.addLayout(prog)

        flt = QHBoxLayout()
        flt.addWidget(QLabel("보기:"))
        self.filter_combo = QComboBox()
        for key, lab in FILTERS:
            self.filter_combo.addItem(lab, key)
        self.filter_combo.currentIndexChanged.connect(self._apply_filter)
        flt.addWidget(self.filter_combo)
        flt.addWidget(QLabel("이름 검색:"))
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("파일/폴더 이름 일부 입력 후 Enter")
        self.search_edit.returnPressed.connect(self._apply_filter)
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.textChanged.connect(lambda t: t or self._apply_filter())
        flt.addWidget(self.search_edit, 1)
        b_exp = QPushButton("모두 펼치기")
        b_exp.clicked.connect(lambda: self.tree.expandAll())
        b_col = QPushButton("모두 접기")
        b_col.clicked.connect(lambda: self.tree.collapseAll())
        flt.addWidget(b_exp)
        flt.addWidget(b_col)
        self.btn_export = QPushButton("결과 내보내기…")
        self.btn_export.setEnabled(False)
        export_menu = QMenu(self)
        export_menu.addAction("CSV (엑셀에서 열기)", lambda: self._export("csv"))
        export_menu.addAction("HTML (브라우저에서 보기)", lambda: self._export("html"))
        self.btn_export.setMenu(export_menu)
        flt.addWidget(self.btn_export)
        self.btn_errors = QPushButton("읽기 오류 0건")
        self.btn_errors.setEnabled(False)
        self.btn_errors.clicked.connect(self._show_errors)
        flt.addWidget(self.btn_errors)
        lay.addLayout(flt)

        self.model = CompareModel(self)
        self.proxy = CompareFilter(self)
        self.proxy.setSourceModel(self.model)
        self.tree = QTreeView()
        self.tree.setModel(self.proxy)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSortingEnabled(True)
        self.tree.sortByColumn(0, Qt.AscendingOrder)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.selectionModel().currentChanged.connect(lambda cur, _: self._show_detail(cur))
        self.tree.doubleClicked.connect(self._double_clicked)
        hdr = self.tree.header()
        hdr.setSectionResizeMode(0, QHeaderView.Interactive)
        hdr.resizeSection(0, 360)
        for c, w in ((1, 110), (2, 85), (3, 140), (4, 110), (5, 85), (6, 140)):
            hdr.resizeSection(c, w)

        self.detail = QTextBrowser()
        self.detail.setOpenLinks(False)
        self.detail.anchorClicked.connect(lambda url: open_location(url.toLocalFile() or url.toString()))

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.tree)
        split.addWidget(self.detail)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([560, 180])
        lay.addWidget(split, 1)

        self.summary_label = QLabel("")
        self.summary_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.summary_label.setStyleSheet("padding:4px; background:#f4f4f4; border:1px solid #ddd")
        lay.addWidget(self.summary_label)

        legend = QLabel(
            "● 동일(확정): 내용 전체 같음   ◐ 동일 추정: 크기+수정일/부분해시 같음   "
            "? 확인 필요   ≠ 이름만 같음(내용 다름)   ◆ 한쪽에만   ◑ 폴더 일부 다름   "
            "— 없음  │  우클릭: 위치 열기 · 정밀 검사"
        )
        legend.setStyleSheet("color:#555")
        lay.addWidget(legend)

        self.setCentralWidget(central)

    def _path_row(self, label):
        row = QHBoxLayout()
        lab = QLabel(label)
        lab.setFixedWidth(80)
        edit = QLineEdit()
        edit.setPlaceholderText("폴더 또는 드라이브 (예: E:\\  또는  E:\\백업2019)")
        btn = QPushButton("찾아보기…")
        btn.clicked.connect(lambda: self._browse(edit))
        row.addWidget(lab)
        row.addWidget(edit, 1)
        row.addWidget(btn)
        return edit, row

    def _browse(self, edit: QLineEdit):
        start = edit.text() or os.path.expanduser("~")
        d = QFileDialog.getExistingDirectory(self, "폴더 선택", start)
        if d:
            edit.setText(os.path.normpath(d))

    def _swap(self):
        a, b = self.left_edit.text(), self.right_edit.text()
        self.left_edit.setText(b)
        self.right_edit.setText(a)

    # ---------------- 설정 저장 ----------------
    def _load_settings(self):
        s = self.settings
        self.left_edit.setText(s.value("left", ""))
        self.right_edit.setText(s.value("right", ""))
        if s.value("mode", "path") == "name":
            self.rb_name.setChecked(True)
        lv = s.value("level", "normal")
        for i in range(self.level_combo.count()):
            if self.level_combo.itemData(i) == lv:
                self.level_combo.setCurrentIndex(i)
        self.cb_copies.setChecked(s.value("copies", "false") == "true")

    def _save_settings(self):
        s = self.settings
        s.setValue("left", self.left_edit.text())
        s.setValue("right", self.right_edit.text())
        s.setValue("mode", "name" if self.rb_name.isChecked() else "path")
        s.setValue("level", self.level_combo.currentData())
        s.setValue("copies", "true" if self.cb_copies.isChecked() else "false")

    def closeEvent(self, e):
        self._save_settings()
        if self.worker and self.worker.isRunning():
            self.worker.stop_event.set()
            self.worker.wait(3000)
        super().closeEvent(e)

    # ---------------- 비교 실행 ----------------
    def _start_compare(self):
        left, right = self.left_edit.text().strip(), self.right_edit.text().strip()
        for label, p in (("왼쪽", left), ("오른쪽", right)):
            if not p or not os.path.isdir(p):
                QMessageBox.warning(self, "폴더 확인", f"{label} 폴더를 찾을 수 없습니다.\n{p}")
                return
        la, ra = os.path.normcase(os.path.abspath(left)), os.path.normcase(os.path.abspath(right))
        if la == ra:
            QMessageBox.warning(self, "폴더 확인", "왼쪽과 오른쪽이 같은 폴더입니다.")
            return
        if ra.startswith(la.rstrip(os.sep) + os.sep) or la.startswith(ra.rstrip(os.sep) + os.sep):
            ok = QMessageBox.question(
                self, "폴더 확인",
                "한쪽 폴더가 다른 쪽 폴더 안에 들어 있습니다.\n결과가 헷갈릴 수 있는데 계속할까요?",
            )
            if ok != QMessageBox.Yes:
                return
        self._save_settings()
        mode = MatchMode.NAME if self.rb_name.isChecked() else MatchMode.PATH
        level = Level(self.level_combo.currentData())

        def job(worker: Worker):
            self.comparer = Comparer(
                left, right, mode, level, self.cb_copies.isChecked(), default_cache_path(),
                progress=worker.report, cancel=worker.stop_event.is_set,
            )
            return self.comparer.run()

        self.model.set_result(None)
        self.result = None
        self._detail_node = None
        self.detail.clear()
        self.summary_label.setText("")
        self._run_worker(job, self._compare_done)

    def _run_worker(self, fn, on_done):
        self.worker = Worker(fn, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.done.connect(on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.cancelled.connect(self._on_cancelled)
        self.worker.finished.connect(lambda: self._set_busy(False))
        self._set_busy(True)
        self._started = time.monotonic()
        self.worker.start()

    def _set_busy(self, busy: bool):
        self.btn_run.setEnabled(not busy)
        self.btn_stop.setEnabled(busy)
        self.btn_export.setEnabled(not busy and self.result is not None)
        if not busy and self.progress.maximum() == 0:
            self.progress.setRange(0, 100)  # 움직이는 막대 상태로 끝났을 때 멈춤

    def _stop(self):
        if self.worker:
            self.worker.stop_event.set()
            self.progress_label.setText("중지하는 중…")

    def _on_progress(self, phase, done, total, detail):
        if total:
            self.progress.setRange(0, total)
            self.progress.setValue(done)
            txt = f"{phase}  {done:,} / {total:,}"
        else:
            self.progress.setRange(0, 0)  # 전체 개수를 모를 때: 움직이는 막대
            txt = f"{phase}  파일 {done:,}개"
        if detail:
            name = detail if len(detail) < 70 else "…" + detail[-68:]
            txt += f"   {name}"
        self.progress_label.setText(txt)

    def _on_failed(self, tb):
        self.progress_label.setText("오류가 발생했습니다.")
        QMessageBox.critical(self, "오류", tb[-3000:])

    def _on_cancelled(self):
        self.progress_label.setText("중지했습니다.")

    def _compare_done(self, result: CompareResult):
        self.result = result
        self.model.set_result(result)
        self._apply_filter()
        self._update_summary()
        secs = time.monotonic() - self._started
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.progress_label.setText(f"완료 ({secs:,.1f}초)")

    def _update_summary(self):
        r = self.result
        if not r:
            return
        self.summary_label.setText("\n".join(summary_lines(r)))
        n_err = len(r.left.errors) + len(r.right.errors)
        self.btn_errors.setText(f"읽기 오류 {n_err:,}건")
        self.btn_errors.setEnabled(n_err > 0)

    def _apply_filter(self):
        self.proxy.set_filter(self.filter_combo.currentData(), self.search_edit.text())
        if self.search_edit.text().strip() or self.filter_combo.currentData() != "all":
            self.tree.expandAll()
        else:
            for r in range(self.proxy.rowCount()):
                self.tree.expand(self.proxy.index(r, 0))

    # ---------------- 상세 / 메뉴 ----------------
    def _node_at(self, proxy_index) -> Node | None:
        if not proxy_index.isValid():
            return None
        return self.proxy.mapToSource(proxy_index).data(NodeRole)

    def _side_path(self, node: Node, side: str) -> str | None:
        rel = node.rel(side)
        if rel is None:
            return None
        root = self.result.scan_of(side).root
        return os.path.join(root, *rel.split("/")) if rel else root

    def _show_detail(self, proxy_index):
        node = self._node_at(proxy_index)
        if node is None or self.result is None:
            return
        self._render_detail(node)

    def _render_detail(self, node: Node):
        self._detail_node = node
        e = html.escape
        r = self.result
        out = [f"<b>{e(node.display_rel or '(최상위)')}</b>"]
        for side in SIDES:
            other = "right" if side == "left" else "left"
            path = self._side_path(node, side)
            st, size, mtime = node_status(r, node, side)
            out.append(f"<p><b>[{SIDE_NAME[side]}]</b> ")
            if path is None:
                out.append("없음</p>")
                continue
            url = QUrl.fromLocalFile(path).toString()
            out.append(f"<a href='{e(url)}'>{e(path)}</a><br>")
            if node.is_dir:
                ds = r.dir_stats[side].get(node.rel(side))
                if ds:
                    parts = [
                        f"{STATUS_LABEL[s]} {ds.counts[s]:,}개({fmt_size(ds.bytes_by_status[s])})"
                        for s in Status if ds.counts[s]
                    ]
                    out.append(
                        f"폴더 판정: <b>{FOLDER_LABEL[ds.status]}</b> · 하위 파일 {ds.file_count:,}개, "
                        f"{fmt_size(ds.total_bytes)}<br>{' · '.join(parts)}"
                    )
            else:
                info = r.scan_of(side).files[node.rel(side)]
                fr = r.results[side].get(node.rel(side))
                out.append(
                    f"크기 {fmt_size(info.size)} ({info.size:,} 바이트) · 수정일 {fmt_time(info.mtime)} · "
                    f"만든 날짜 {fmt_time(info.ctime) or '-'} <span style='color:#888'>(참고용: 복사하면 바뀜)</span><br>"
                )
                if fr:
                    out.append(f"판정: <b>{STATUS_LABEL[fr.status]}</b> — {e(fr.note)}")
                    if r.mode == MatchMode.NAME and fr.matches:
                        links = []
                        for m in fr.matches[:20]:
                            mp = os.path.join(r.scan_of(other).root, *m.split("/"))
                            links.append(f"<a href='{e(QUrl.fromLocalFile(mp).toString())}'>{e(m)}</a>")
                        more = f" 외 {len(fr.matches) - 20}개" if len(fr.matches) > 20 else ""
                        out.append(f"<br>{SIDE_NAME[other]}에서 매칭: " + ", ".join(links) + more)
            out.append("</p>")
        self.detail.setHtml("".join(out))

    def _double_clicked(self, proxy_index):
        node = self._node_at(proxy_index)
        if node is None or node.is_dir:
            return
        side = "left" if proxy_index.column() <= 3 else "right"
        path = self._side_path(node, side) or self._side_path(node, "right" if side == "left" else "left")
        if path:
            open_location(path)

    def _context_menu(self, pos):
        idx = self.tree.indexAt(pos)
        node = self._node_at(idx)
        if node is None:
            return
        menu = QMenu(self)
        for side in SIDES:
            path = self._side_path(node, side)
            act = menu.addAction(f"{SIDE_NAME[side]} 위치 열기", lambda p=path: open_location(p))
            act.setEnabled(path is not None)
        menu.addSeparator()
        menu.addAction("선택 항목 정밀 검사 (전체 해시로 확정)", self._recheck_selected)
        menu.addAction("경로 복사", lambda: self._copy_path(node))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _copy_path(self, node: Node):
        paths = [p for p in (self._side_path(node, s) for s in SIDES) if p]
        QApplication.clipboard().setText("\n".join(paths))

    def _recheck_selected(self):
        if not self.result or not self.comparer or (self.worker and self.worker.isRunning()):
            return
        rels = {"left": set(), "right": set()}

        def collect(node: Node):
            if node.is_dir:
                for ch in node.children:
                    collect(ch)
                return
            for side in SIDES:
                rel = node.rel(side)
                if rel is not None:
                    fr = self.result.results[side].get(rel)
                    if fr and fr.status in (Status.LIKELY, Status.CHECK):
                        rels[side].add(rel)

        for idx in self.tree.selectionModel().selectedRows(0):
            node = self._node_at(idx)
            if node:
                collect(node)
        if not rels["left"] and not rels["right"]:
            QMessageBox.information(
                self, "정밀 검사",
                "선택한 항목 중 정밀 검사가 필요한 파일(동일 추정·확인 필요)이 없습니다.",
            )
            return
        result, comparer = self.result, self.comparer

        def job(worker: Worker):
            comparer.progress = worker.report
            comparer.cancel = worker.stop_event.is_set
            comparer.recheck(result, rels)
            return result

        self._run_worker(job, self._recheck_done)

    def _recheck_done(self, result):
        node = self._detail_node
        self._apply_filter()  # 판정이 바뀌었으니 필터를 다시 계산
        self._update_summary()
        if node is not None:
            self._render_detail(node)
        self.progress.setRange(0, 100)
        self.progress.setValue(100)
        self.progress_label.setText("정밀 검사 완료")

    # ---------------- 내보내기 / 오류 ----------------
    def _export(self, kind: str):
        if not self.result:
            return
        ext = "csv" if kind == "csv" else "html"
        default = os.path.join(os.path.expanduser("~"), f"폴더비교_{time.strftime('%Y%m%d_%H%M')}.{ext}")
        path, _ = QFileDialog.getSaveFileName(self, "결과 내보내기", default, f"*.{ext}")
        if not path:
            return
        try:
            n = export_csv(self.result, path) if kind == "csv" else export_html(self.result, path)
        except OSError as e:
            QMessageBox.critical(self, "내보내기 실패", str(e))
            return
        QMessageBox.information(self, "내보내기", f"{n:,}줄을 저장했습니다.\n{path}")

    def _show_errors(self):
        if not self.result:
            return
        lines = []
        for side in SIDES:
            for p, msg in self.result.scan_of(side).errors:
                lines.append(f"[{SIDE_NAME[side]}] {p} — {msg}")
        box = QMessageBox(self)
        box.setWindowTitle("읽을 수 없었던 폴더/파일")
        box.setText(f"{len(lines):,}건 (권한이 없거나 손상된 항목은 비교에서 빠졌습니다)")
        box.setDetailedText("\n".join(lines))
        box.exec()
