"""경로·표시 형식 관련 도우미. (파일을 수정하는 기능은 없음)"""
from __future__ import annotations

import os
import subprocess
import sys
import time


def io_path(path: str) -> str:
    """Windows에서 260자 넘는 긴 경로도 읽을 수 있도록 \\\\?\\ 접두어를 붙인다."""
    if os.name != "nt":
        return path
    p = os.path.abspath(path)
    if p.startswith("\\\\?\\"):
        return p
    if p.startswith("\\\\"):
        return "\\\\?\\UNC\\" + p[2:]
    return "\\\\?\\" + p


def fmt_size(n: int | None) -> str:
    if n is None:
        return ""
    if n < 1024:
        return f"{n} B"
    value = float(n)
    for unit in ("KB", "MB", "GB", "TB"):
        value /= 1024
        if value < 1024 or unit == "TB":
            return f"{value:,.1f} {unit}"
    return f"{n} B"


def fmt_time(ts: float | None) -> str:
    if ts is None or ts <= 0:
        return ""
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts))
    except (OverflowError, OSError, ValueError):
        return ""


def open_location(path: str) -> None:
    """탐색기(파인더)에서 해당 파일 위치를 연다. 파일을 수정하지 않는다."""
    if sys.platform.startswith("win"):
        if os.path.isdir(path):
            subprocess.Popen(["explorer", os.path.normpath(path)])
        else:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])
    else:
        target = path if os.path.isdir(path) else os.path.dirname(path)
        subprocess.Popen(["xdg-open", target])


def default_cache_path() -> str:
    """해시 캐시 위치. 비교 대상 드라이브에는 아무것도 쓰지 않는다."""
    base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "FolderCompare", "hash_cache.sqlite3")
