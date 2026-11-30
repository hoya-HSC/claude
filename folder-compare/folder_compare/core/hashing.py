"""파일 내용 해시 + 캐시. 파일은 읽기만 한다."""
from __future__ import annotations

import hashlib
import os
import sqlite3
import threading
from typing import Callable

from .fsutil import io_path
from .models import Cancelled, FileInfo

CHUNK = 64 * 1024          # 부분 해시: 앞/중간/끝 각 64KB
BLOCK = 1024 * 1024        # 전체 해시 읽기 단위
SMALL_LIMIT = 3 * CHUNK    # 이보다 작은 파일은 부분 해시 = 전체 내용 해시


def is_small(size: int) -> bool:
    return size <= SMALL_LIMIT


def partial_hash(path: str, size: int) -> str:
    h = hashlib.blake2b(digest_size=16)
    h.update(size.to_bytes(8, "little"))
    with open(io_path(path), "rb") as f:
        if is_small(size):
            h.update(f.read())
        else:
            for offset in (0, size // 2 - CHUNK // 2, size - CHUNK):
                f.seek(offset)
                h.update(f.read(CHUNK))
    return h.hexdigest()


def full_hash(path: str, cancel: Callable[[], bool] | None = None) -> str:
    h = hashlib.blake2b(digest_size=20)
    with open(io_path(path), "rb") as f:
        while True:
            if cancel and cancel():
                raise Cancelled()
            block = f.read(BLOCK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


class HashCache:
    """(경로, 크기, 수정시각)이 같으면 해시를 다시 계산하지 않는다.

    캐시 파일은 프로그램용 폴더(LOCALAPPDATA)에 저장되고, 비교 대상 드라이브에는
    아무것도 쓰지 않는다. path=None 이면 메모리에서만 동작한다.
    """

    def __init__(self, path: str | None):
        self._lock = threading.Lock()
        target = ":memory:"
        if path:
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                target = path
            except OSError:
                target = ":memory:"
        try:
            self._db = sqlite3.connect(target, check_same_thread=False)
        except sqlite3.Error:
            self._db = sqlite3.connect(":memory:", check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS hashes ("
            " path TEXT, kind TEXT, size INTEGER, mtime_ns INTEGER, digest TEXT,"
            " PRIMARY KEY (path, kind))"
        )
        self._pending = 0

    def get(self, info: FileInfo, kind: str) -> str | None:
        with self._lock:
            row = self._db.execute(
                "SELECT size, mtime_ns, digest FROM hashes WHERE path=? AND kind=?",
                (info.path, kind),
            ).fetchone()
        if row and row[0] == info.size and row[1] == info.mtime_ns:
            return row[2]
        return None

    def put(self, info: FileInfo, kind: str, digest: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT OR REPLACE INTO hashes VALUES (?,?,?,?,?)",
                (info.path, kind, info.size, info.mtime_ns, digest),
            )
            self._pending += 1
            if self._pending >= 200:
                self._db.commit()
                self._pending = 0

    def close(self) -> None:
        with self._lock:
            try:
                self._db.commit()
                self._db.close()
            except sqlite3.Error:
                pass


class Hasher:
    def __init__(self, cache: HashCache, cancel: Callable[[], bool] | None = None):
        self.cache = cache
        self.cancel = cancel

    def partial(self, info: FileInfo) -> str:
        d = self.cache.get(info, "partial")
        if d is None:
            d = partial_hash(info.path, info.size)
            self.cache.put(info, "partial", d)
        return d

    def full(self, info: FileInfo) -> str:
        d = self.cache.get(info, "full")
        if d is None:
            d = full_hash(info.path, self.cancel)
            self.cache.put(info, "full", d)
        return d
