"""두 폴더 비교: 스캔 → 파일명 매칭 → 검증 → 폴더 단위 집계 → 트리."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable

from .hashing import HashCache, Hasher
from .models import (
    STATUS_PRIORITY,
    Cancelled,
    DirStats,
    FileInfo,
    FileResult,
    Level,
    MatchMode,
    ScanResult,
    Status,
)
from .scanner import scan
from .verifier import Verifier

ProgressFn = Callable[[str, int, int, str], None]
CancelFn = Callable[[], bool]

SIDES = ("left", "right")

# "a (1).jpg", "a - 복사본.jpg", "a - 복사본 (2).jpg", "a - Copy.jpg", "a copy 2.jpg"
_COPY_RE = re.compile(
    r"(?:\s*\(\d+\)|\s*-\s*(?:복사본|copy)(?:\s*\(\d+\))?|\s+copy(?:\s+\d+)?)+$",
    re.IGNORECASE,
)


def path_key(rel: str) -> str:
    return rel.casefold()


def name_key(name: str, group_copies: bool = False) -> str:
    n = name.casefold()
    if group_copies:
        stem, ext = os.path.splitext(n)
        cleaned = _COPY_RE.sub("", stem).strip()
        if cleaned:
            n = cleaned + ext
    return n


@dataclass
class Node:
    """좌우 폴더 구조를 합친 트리의 한 줄."""

    name: str
    is_dir: bool
    parent: "Node | None"
    left: str | None = None    # 왼쪽에서의 상대경로 (없으면 None)
    right: str | None = None
    children: list["Node"] = field(default_factory=list)
    row: int = 0

    def rel(self, side: str) -> str | None:
        return self.left if side == "left" else self.right

    @property
    def display_rel(self) -> str:
        return self.left if self.left is not None else (self.right or "")


@dataclass
class CompareResult:
    left: ScanResult
    right: ScanResult
    mode: MatchMode
    level: Level
    group_copies: bool
    results: dict[str, dict[str, FileResult]]  # side -> rel -> FileResult
    dir_stats: dict[str, dict[str, DirStats]] = field(default_factory=dict)
    tree: Node | None = None

    def scan_of(self, side: str) -> ScanResult:
        return self.left if side == "left" else self.right


class Comparer:
    def __init__(
        self,
        left_root: str,
        right_root: str,
        mode: MatchMode = MatchMode.PATH,
        level: Level = Level.NORMAL,
        group_copies: bool = False,
        cache_path: str | None = None,
        progress: ProgressFn | None = None,
        cancel: CancelFn | None = None,
    ):
        self.left_root = left_root
        self.right_root = right_root
        self.mode = mode
        self.level = level
        self.group_copies = group_copies
        self.cache_path = cache_path
        self.progress = progress or (lambda *a: None)
        self.cancel = cancel or (lambda: False)

    # ---- 매칭 ----
    def _key(self, info: FileInfo) -> str:
        if self.mode == MatchMode.PATH:
            return path_key(info.rel)
        return name_key(info.name, self.group_copies)

    def _build_index(self, scan_result: ScanResult) -> dict[str, list[str]]:
        index: dict[str, list[str]] = {}
        for rel, info in scan_result.files.items():
            index.setdefault(self._key(info), []).append(rel)
        return index

    def _resolve(self, info: FileInfo, other: ScanResult, index, verifier: Verifier) -> FileResult:
        cands = index.get(self._key(info), [])
        if not cands:
            why = "반대쪽 같은 경로에 없음" if self.mode == MatchMode.PATH else "반대쪽에 같은 이름의 파일 없음"
            return FileResult(Status.ONLY, [], why)
        outcomes = [(*verifier.compare(info, other.files[c]), c) for c in cands]
        best = min(outcomes, key=lambda o: STATUS_PRIORITY[o[0]])
        matches = [c for st, _, c in outcomes if st == best[0]]
        note = best[1]
        if len(cands) > 1:
            note += f" (같은 이름 {len(cands)}개 중 {len(matches)}개 해당)"
        return FileResult(best[0], matches, note)

    # ---- 실행 ----
    def run(self) -> CompareResult:
        left = scan(self.left_root, self.progress, self.cancel, "왼쪽")
        right = scan(self.right_root, self.progress, self.cancel, "오른쪽")
        result = CompareResult(left, right, self.mode, self.level, self.group_copies, {"left": {}, "right": {}})
        self._verify(result, self.level, {s: list(result.scan_of(s).files) for s in SIDES})
        finalize(result)
        return result

    def recheck(self, result: CompareResult, rels: dict[str, Iterable[str]]) -> None:
        """선택한 파일을 전체 해시(정밀)로 다시 검증. 매칭 상대방도 함께 갱신한다."""
        targets = {s: set(rels.get(s, ())) for s in SIDES}
        indexes = {s: self._build_index(result.scan_of(s)) for s in SIDES}
        # 반대쪽 후보도 판정이 바뀔 수 있으므로 포함
        for side, other in (("left", "right"), ("right", "left")):
            for rel in list(targets[side]):
                info = result.scan_of(side).files[rel]
                targets[other].update(indexes[other].get(self._key(info), []))
        self._verify(result, Level.PRECISE, {s: sorted(targets[s]) for s in SIDES}, indexes)
        finalize(result)

    def _verify(self, result: CompareResult, level: Level, todo: dict[str, list[str]], indexes=None) -> None:
        cache = HashCache(self.cache_path)
        try:
            verifier = Verifier(level, Hasher(cache, self.cancel))
            indexes = indexes or {s: self._build_index(result.scan_of(s)) for s in SIDES}
            total = sum(len(v) for v in todo.values())
            done = 0
            for side, other in (("left", "right"), ("right", "left")):
                own_scan, other_scan = result.scan_of(side), result.scan_of(other)
                for rel in todo[side]:
                    if self.cancel():
                        raise Cancelled()
                    info = own_scan.files[rel]
                    result.results[side][rel] = self._resolve(info, other_scan, indexes[other], verifier)
                    done += 1
                    if done % 50 == 0 or info.size > 50 * 1024 * 1024:
                        self.progress("비교·검증 중", done, total, info.path)
            self.progress("비교·검증 중", total, total, "")
        finally:
            cache.close()


# ---- 집계 / 트리 ----

def _ancestors(rel: str) -> list[str]:
    parts = rel.split("/")[:-1]
    out = [""]
    for i in range(len(parts)):
        out.append("/".join(parts[: i + 1]))
    return out


def aggregate(result: CompareResult) -> None:
    for side in SIDES:
        sc = result.scan_of(side)
        stats = {"": DirStats()}
        for d in sc.dirs:
            stats[d] = DirStats()
        for rel, fr in result.results[side].items():
            size = sc.files[rel].size
            for anc in _ancestors(rel):
                st = stats.get(anc)
                if st is None:
                    st = stats[anc] = DirStats()
                st.add(fr.status, size)
        result.dir_stats[side] = stats


def build_tree(result: CompareResult) -> Node:
    root = Node("", True, None, left="", right="")
    index: dict[str, Node] = {"d:": root}

    def get(rel: str, is_dir: bool) -> Node:
        key = ("d:" if is_dir else "f:") + rel.casefold()
        node = index.get(key)
        if node is None:
            parent_rel, _, name = rel.rpartition("/")
            parent = get(parent_rel, True) if parent_rel else root
            node = Node(name, is_dir, parent)
            parent.children.append(node)
            index[key] = node
        return node

    for side in SIDES:
        sc = result.scan_of(side)
        for d in sc.dirs:
            setattr(get(d, True), side, d)
        for f in sc.files:
            setattr(get(f, False), side, f)

    def finish(node: Node) -> None:
        node.children.sort(key=lambda n: (not n.is_dir, n.name.casefold()))
        for i, ch in enumerate(node.children):
            ch.row = i
            if ch.is_dir:
                finish(ch)

    finish(root)
    return root


def finalize(result: CompareResult) -> None:
    aggregate(result)
    if result.tree is None:
        result.tree = build_tree(result)


def node_status(result: CompareResult, node: Node, side: str):
    """(Status 또는 FolderStatus 또는 None, 크기, 수정시각)"""
    rel = node.rel(side)
    if rel is None:
        return None, None, None
    if node.is_dir:
        st = result.dir_stats[side].get(rel)
        if st is None:
            return None, None, None
        return st.status, st.total_bytes, None
    info = result.scan_of(side).files[rel]
    fr = result.results[side].get(rel)
    return (fr.status if fr else None), info.size, info.mtime


def summary(result: CompareResult) -> dict[str, DirStats]:
    return {s: result.dir_stats[s][""] for s in SIDES}
