"""폴더 순회 (읽기 전용)."""
from __future__ import annotations

import os
import stat as stat_mod
from typing import Callable

from .fsutil import io_path
from .models import Cancelled, FileInfo, ScanResult

# 시스템이 만드는 폴더: 비교 의미가 없고 권한 오류만 남
SKIP_DIRS = {"$recycle.bin", "recycler", "system volume information"}
# 탐색기/파인더가 자동으로 만드는 파일: 차이로 잡히면 잡음만 됨
IGNORE_FILES = {"thumbs.db", "desktop.ini", ".ds_store"}

ProgressFn = Callable[[str, int, int, str], None]
CancelFn = Callable[[], bool]

_REPARSE = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT


def _is_link_like(entry: os.DirEntry) -> bool:
    """심볼릭 링크 / Windows 정션은 따라가지 않는다 (무한 루프·중복 방지)."""
    if entry.is_symlink():
        return True
    is_junction = getattr(entry, "is_junction", None)
    if is_junction is not None and is_junction():
        return True
    try:
        attrs = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & _REPARSE)


def _ctime(st: os.stat_result) -> float | None:
    birth = getattr(st, "st_birthtime", None)
    if birth:
        return birth
    if os.name == "nt":
        return st.st_ctime  # Windows에서는 st_ctime이 만든 날짜
    return None  # 리눅스의 st_ctime은 "변경 시각"이라 만든 날짜가 아님


def scan(
    root: str,
    progress: ProgressFn | None = None,
    cancel: CancelFn | None = None,
    label: str = "",
) -> ScanResult:
    root = os.path.abspath(root)
    result = ScanResult(root=root)
    if not os.path.isdir(root):
        result.errors.append((root, "폴더를 찾을 수 없습니다"))
        return result

    stack: list[tuple[str, str]] = [("", io_path(root))]
    count = 0
    while stack:
        rel, path = stack.pop()
        try:
            it = os.scandir(path)
        except OSError as e:
            result.errors.append((os.path.join(root, *rel.split("/")) if rel else root, e.strerror or str(e)))
            continue
        with it:
            for entry in it:
                if cancel and cancel():
                    raise Cancelled()
                name = entry.name
                child_rel = f"{rel}/{name}" if rel else name
                try:
                    if entry.is_dir(follow_symlinks=False):
                        if name.casefold() in SKIP_DIRS or _is_link_like(entry):
                            continue
                        result.dirs.add(child_rel)
                        stack.append((child_rel, entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        if name.casefold() in IGNORE_FILES:
                            continue
                        st = entry.stat(follow_symlinks=False)
                        if not stat_mod.S_ISREG(st.st_mode):
                            continue
                        result.files[child_rel] = FileInfo(
                            rel=child_rel,
                            name=name,
                            path=os.path.join(root, *child_rel.split("/")),
                            size=st.st_size,
                            mtime_ns=st.st_mtime_ns,
                            ctime=_ctime(st),
                        )
                        count += 1
                        if progress and count % 500 == 0:
                            progress(f"{label} 폴더 읽는 중", count, 0, child_rel)
                except OSError as e:
                    result.errors.append((os.path.join(root, *child_rel.split("/")), e.strerror or str(e)))
    if progress:
        progress(f"{label} 폴더 읽는 중", count, 0, "")
    return result
