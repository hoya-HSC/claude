"""두 파일이 같은지 단계별로 검증한다."""
from __future__ import annotations

from .hashing import Hasher, is_small
from .models import FileInfo, Level, Status

TIME_TOLERANCE = 2.0  # FAT32/exFAT은 수정시각을 2초 단위로 저장


def compare_mtime(a: float, b: float) -> tuple[bool, str]:
    """수정 날짜 비교. (같은지, 설명)"""
    diff = abs(a - b)
    if diff <= TIME_TOLERANCE:
        return True, "수정일 같음"
    # FAT 계열 드라이브는 현지시각으로 저장해 서머타임/시간대 차이로 정확히 1시간씩 어긋나기도 함
    if abs(diff - 3600) <= TIME_TOLERANCE:
        return True, "수정일 같음(1시간 차이: 시간대 차이로 추정)"
    return False, "수정일 다름"


class Verifier:
    def __init__(self, level: Level, hasher: Hasher):
        self.level = level
        self.hasher = hasher
        self._memo: dict[tuple[str, str], tuple[Status, str]] = {}

    def compare(self, a: FileInfo, b: FileInfo) -> tuple[Status, str]:
        key = (a.path, b.path) if a.path <= b.path else (b.path, a.path)
        hit = self._memo.get(key)
        if hit is None:
            hit = self._compare(a, b)
            self._memo[key] = hit
        return hit

    def _compare(self, a: FileInfo, b: FileInfo) -> tuple[Status, str]:
        if a.size != b.size:
            return Status.DIFF, "크기 다름"
        time_same, time_note = compare_mtime(a.mtime, b.mtime)

        if a.size == 0:
            return Status.SAME, "둘 다 0바이트"

        if self.level == Level.FAST:
            if time_same:
                return Status.LIKELY, f"크기 같음 · {time_note}"
            return Status.CHECK, "크기 같음 · 수정일 다름 (정밀 검사로 확인 필요)"

        try:
            if self.level == Level.NORMAL or is_small(a.size):
                # 작은 파일은 부분 해시가 곧 전체 내용 해시
                same = self.hasher.partial(a) == self.hasher.partial(b)
                if not same:
                    return Status.DIFF, f"크기 같음 · 내용 다름 · {time_note}"
                if is_small(a.size):
                    return Status.SAME, f"내용 전체 같음 · {time_note}"
                return Status.LIKELY, f"크기 같음 · 부분 해시 같음 · {time_note}"

            same = self.hasher.full(a) == self.hasher.full(b)
            if same:
                return Status.SAME, f"내용 전체 같음 · {time_note}"
            return Status.DIFF, f"크기 같음 · 내용 다름 · {time_note}"
        except OSError as e:
            return Status.CHECK, f"파일 읽기 실패: {e.strerror or e}"
