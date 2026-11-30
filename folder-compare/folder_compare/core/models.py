"""비교 결과를 담는 데이터 구조."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from enum import Enum


class Status(str, Enum):
    """파일 하나의 판정 결과 (반대쪽과 비교한 결과)."""

    SAME = "same"      # 동일(확정): 내용 전체가 같음
    LIKELY = "likely"  # 동일 추정: 크기+수정일 또는 크기+부분해시가 같음
    CHECK = "check"    # 확인 필요: 크기는 같은데 수정일이 다름 (빠름 모드) / 읽기 실패
    DIFF = "diff"      # 이름만 같음: 크기나 내용이 다름
    ONLY = "only"      # 한쪽에만: 반대쪽에 매칭되는 파일이 없음


STATUS_LABEL = {
    Status.SAME: "동일(확정)",
    Status.LIKELY: "동일 추정",
    Status.CHECK: "확인 필요",
    Status.DIFF: "이름만 같음",
    Status.ONLY: "한쪽에만",
}

# 숫자가 작을수록 "더 같은" 판정
STATUS_PRIORITY = {
    Status.SAME: 0,
    Status.LIKELY: 1,
    Status.CHECK: 2,
    Status.DIFF: 3,
    Status.ONLY: 4,
}


class FolderStatus(str, Enum):
    SAME = "same"      # 하위 파일이 모두 동일(확정)
    LIKELY = "likely"  # 하위 파일이 모두 동일 또는 동일 추정
    ONLY = "only"      # 하위 파일이 모두 한쪽에만
    MIXED = "mixed"    # 섞여 있음
    EMPTY = "empty"    # 파일이 하나도 없음


FOLDER_LABEL = {
    FolderStatus.SAME: "동일(확정)",
    FolderStatus.LIKELY: "동일 추정",
    FolderStatus.ONLY: "한쪽에만",
    FolderStatus.MIXED: "일부 다름",
    FolderStatus.EMPTY: "빈 폴더",
}


class MatchMode(str, Enum):
    PATH = "path"  # 같은 상대경로 + 같은 이름
    NAME = "name"  # 위치와 상관없이 같은 이름


class Level(str, Enum):
    FAST = "fast"        # 크기 + 수정일
    NORMAL = "normal"    # 크기 + 부분 해시
    PRECISE = "precise"  # 크기 + 전체 해시


LEVEL_LABEL = {
    Level.FAST: "빠름 (크기+수정일)",
    Level.NORMAL: "보통 (크기+부분 해시)",
    Level.PRECISE: "정밀 (전체 해시)",
}


@dataclass(slots=True)
class FileInfo:
    rel: str            # 루트 기준 상대경로, 구분자는 항상 '/'
    name: str
    path: str           # 화면 표시용 전체 경로
    size: int
    mtime_ns: int
    ctime: float | None  # 만든 날짜 (참고용, 없으면 None)

    @property
    def mtime(self) -> float:
        return self.mtime_ns / 1e9


@dataclass
class ScanResult:
    root: str
    files: dict[str, FileInfo] = field(default_factory=dict)
    dirs: set[str] = field(default_factory=set)
    errors: list[tuple[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class FileResult:
    status: Status
    matches: list[str]  # 반대쪽에서 매칭된 파일의 상대경로
    note: str           # 판정 근거


@dataclass
class DirStats:
    counts: Counter = field(default_factory=Counter)  # Status -> 개수
    bytes_by_status: Counter = field(default_factory=Counter)
    total_bytes: int = 0
    file_count: int = 0

    def add(self, status: Status, size: int) -> None:
        self.counts[status] += 1
        self.bytes_by_status[status] += size
        self.total_bytes += size
        self.file_count += 1

    @property
    def status(self) -> FolderStatus:
        n = self.file_count
        if n == 0:
            return FolderStatus.EMPTY
        if self.counts[Status.SAME] == n:
            return FolderStatus.SAME
        if self.counts[Status.SAME] + self.counts[Status.LIKELY] == n:
            return FolderStatus.LIKELY
        if self.counts[Status.ONLY] == n:
            return FolderStatus.ONLY
        return FolderStatus.MIXED


class Cancelled(Exception):
    """사용자가 중지를 눌렀을 때."""
