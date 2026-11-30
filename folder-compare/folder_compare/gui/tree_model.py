"""좌우 비교 트리를 Qt 뷰에 보여주는 모델 + 필터."""
from __future__ import annotations

from PySide6.QtCore import QAbstractItemModel, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QBrush, QColor

from ..core.compare import CompareResult, Node, node_status
from ..core.fsutil import fmt_size, fmt_time
from ..core.models import (
    FOLDER_LABEL,
    STATUS_LABEL,
    STATUS_PRIORITY,
    FolderStatus,
    Status,
)

COLUMNS = ["이름", "왼쪽 상태", "왼쪽 크기", "왼쪽 수정일", "오른쪽 상태", "오른쪽 크기", "오른쪽 수정일"]
SIDE_OF_COL = {1: "left", 2: "left", 3: "left", 4: "right", 5: "right", 6: "right"}

SortRole = Qt.UserRole + 1
NodeRole = Qt.UserRole + 2

COLORS = {
    Status.SAME: "#c8e6c9",
    Status.LIKELY: "#e8f5e9",
    Status.CHECK: "#fff3c4",
    Status.DIFF: "#ffd8b0",
    Status.ONLY: "#dbe7ff",
    FolderStatus.SAME: "#c8e6c9",
    FolderStatus.LIKELY: "#e8f5e9",
    FolderStatus.ONLY: "#dbe7ff",
    FolderStatus.MIXED: "#ffe8cc",
    FolderStatus.EMPTY: "#eeeeee",
}
ICONS = {
    Status.SAME: "●", Status.LIKELY: "◐", Status.CHECK: "?", Status.DIFF: "≠", Status.ONLY: "◆",
    FolderStatus.SAME: "●", FolderStatus.LIKELY: "◐", FolderStatus.ONLY: "◆",
    FolderStatus.MIXED: "◑", FolderStatus.EMPTY: "○",
}
_FOLDER_PRIORITY = {
    FolderStatus.SAME: 0, FolderStatus.LIKELY: 1, FolderStatus.MIXED: 2.5,
    FolderStatus.ONLY: 4, FolderStatus.EMPTY: 5,
}

_BRUSHES = {k: QBrush(QColor(v)) for k, v in COLORS.items()}
_BLACK = QBrush(QColor("#202020"))
_GRAY = QBrush(QColor("#9a9a9a"))


def label_of(st) -> str:
    if st is None:
        return "— 없음"
    lab = FOLDER_LABEL[st] if isinstance(st, FolderStatus) else STATUS_LABEL[st]
    return f"{ICONS[st]} {lab}"


class CompareModel(QAbstractItemModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.result: CompareResult | None = None
        self.root: Node | None = None

    def set_result(self, result: CompareResult | None) -> None:
        self.beginResetModel()
        self.result = result
        self.root = result.tree if result else None
        self.endResetModel()

    # ---- 구조 ----
    def _node(self, index: QModelIndex) -> Node:
        return index.internalPointer() if index.isValid() else self.root

    def index(self, row, column, parent=QModelIndex()):
        if self.root is None:
            return QModelIndex()
        p = self._node(parent)
        if 0 <= row < len(p.children):
            return self.createIndex(row, column, p.children[row])
        return QModelIndex()

    def parent(self, index=QModelIndex()):
        if not index.isValid():
            return QModelIndex()
        node: Node = index.internalPointer()
        p = node.parent
        if p is None or p is self.root:
            return QModelIndex()
        return self.createIndex(p.row, 0, p)

    def rowCount(self, parent=QModelIndex()):
        if self.root is None or parent.column() > 0:
            return 0
        n = self._node(parent)
        return len(n.children) if n.is_dir else 0

    def columnCount(self, parent=QModelIndex()):
        return len(COLUMNS)

    def hasChildren(self, parent=QModelIndex()):
        if self.root is None:
            return False
        n = self._node(parent)
        return n.is_dir and bool(n.children)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return COLUMNS[section]
        return None

    # ---- 표시 ----
    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or self.result is None:
            return None
        node: Node = index.internalPointer()
        col = index.column()
        if role == NodeRole:
            return node
        if col == 0:
            if role == Qt.DisplayRole:
                return ("📁 " if node.is_dir else "📄 ") + node.name
            if role == SortRole:
                return node.name.casefold()
            if role == Qt.ToolTipRole:
                return node.display_rel
            return None

        side = SIDE_OF_COL[col]
        st, size, mtime = node_status(self.result, node, side)
        kind = (col - 1) % 3  # 0 상태, 1 크기, 2 수정일
        if role == Qt.DisplayRole:
            if kind == 0:
                return label_of(st)
            if kind == 1:
                return fmt_size(size)
            return fmt_time(mtime)
        if role == SortRole:
            if kind == 0:
                if st is None:
                    return 99.0
                return float(_FOLDER_PRIORITY[st] if isinstance(st, FolderStatus) else STATUS_PRIORITY[st])
            if kind == 1:
                return -1 if size is None else size
            return mtime or 0.0
        if role == Qt.BackgroundRole and kind == 0 and st is not None:
            return _BRUSHES[st]
        if role == Qt.ForegroundRole:
            return _GRAY if st is None else _BLACK
        if role == Qt.TextAlignmentRole and kind == 1:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if role == Qt.ToolTipRole and kind == 0 and not node.is_dir:
            rel = node.rel(side)
            fr = self.result.results[side].get(rel) if rel is not None else None
            return fr.note if fr else None
        return None


# ---- 필터 ----
FILTERS = [
    ("all", "전체"),
    ("diff", "차이만 (동일 아닌 것)"),
    ("same", "동일·동일 추정만"),
    ("only", "한쪽에만 있는 것"),
    ("check", "확인 필요·이름만 같음"),
]
_SAMEISH = {Status.SAME, Status.LIKELY}


class CompareFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "all"
        self.text = ""
        self.setRecursiveFilteringEnabled(True)
        self.setSortRole(SortRole)
        self.setDynamicSortFilter(False)

    def set_filter(self, kind: str, text: str) -> None:
        # 펼쳐진 행이 많을 때 invalidateFilter()는 행을 하나씩 지우며 매우 느려지므로
        # 원본 모델 리셋 신호로 필터를 처음부터 다시 계산하게 한다 (펼침 상태는 호출한 쪽에서 다시 맞춤).
        src: CompareModel = self.sourceModel()
        src.beginResetModel()
        self.kind = kind
        self.text = text.strip().casefold()
        src.endResetModel()

    def _status_ok(self, node: Node, result: CompareResult) -> bool:
        if self.kind == "all":
            return True
        if node.is_dir:
            one_side = (node.left is None) != (node.right is None)
            return one_side and self.kind in ("diff", "only")
        sts = [node_status(result, node, s)[0] for s in ("left", "right")]
        sts = [s for s in sts if s is not None]
        if self.kind == "diff":
            return any(s not in _SAMEISH for s in sts)
        if self.kind == "same":
            return any(s in _SAMEISH for s in sts)
        if self.kind == "only":
            return Status.ONLY in sts
        if self.kind == "check":
            return any(s in (Status.CHECK, Status.DIFF) for s in sts)
        return True

    def filterAcceptsRow(self, source_row, source_parent):
        model: CompareModel = self.sourceModel()
        if model.result is None:
            return False
        idx = model.index(source_row, 0, source_parent)
        node: Node = idx.internalPointer()
        if self.text and self.text not in node.name.casefold():
            return False
        if node.is_dir and self.kind == "all" and self.text:
            return True
        return self._status_ok(node, model.result)

    def lessThan(self, left, right):
        ln, rn = left.data(NodeRole), right.data(NodeRole)
        if ln is not None and rn is not None and ln.is_dir != rn.is_dir:
            # 폴더는 항상 위쪽
            return ln.is_dir if self.sortOrder() == Qt.AscendingOrder else rn.is_dir
        a, b = left.data(SortRole), right.data(SortRole)
        try:
            return a < b
        except TypeError:
            return str(a) < str(b)
