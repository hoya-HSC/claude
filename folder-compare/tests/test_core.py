import csv
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from folder_compare.core.compare import Comparer, name_key, node_status  # noqa: E402
from folder_compare.core.hashing import SMALL_LIMIT  # noqa: E402
from folder_compare.core.models import Cancelled, FolderStatus, Level, MatchMode, Status  # noqa: E402
from folder_compare.core.verifier import compare_mtime  # noqa: E402
from folder_compare.export.report import export_csv, export_html  # noqa: E402

T0 = 1_600_000_000


def mk(root, rel, data: bytes, mtime=T0):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    os.utime(p, (mtime, mtime))
    return p


BIG = SMALL_LIMIT + 10_000


@pytest.fixture
def trees(tmp_path):
    L, R = str(tmp_path / "L"), str(tmp_path / "R")
    os.makedirs(L)
    os.makedirs(R)
    mk(L, "photos/a.jpg", b"A" * 100)
    mk(R, "photos/a.jpg", b"A" * 100)                    # 동일
    mk(L, "photos/b.jpg", b"B" * 100)
    mk(R, "photos/b.jpg", b"X" * 100)                    # 같은 크기, 내용 다름
    mk(L, "photos/c.jpg", b"C" * 100)
    mk(R, "photos/c.jpg", b"C" * 200)                    # 크기 다름
    mk(L, "photos/only_left.jpg", b"L")
    mk(R, "docs/only_right.txt", b"R")
    mk(L, "moved/m.jpg", b"M" * 50)
    mk(R, "elsewhere/m.jpg", b"M" * 50)                  # 위치만 다름
    # 큰 파일: 앞/중간/끝은 같고 그 사이만 다름 → 보통=추정, 정밀=다름
    big_l = bytearray(b"Z" * BIG)
    big_r = bytearray(big_l)
    big_r[70_000] = ord("Q")
    mk(L, "video/big.mp4", bytes(big_l))
    mk(R, "video/big.mp4", bytes(big_r))
    mk(L, "same_folder/x.txt", b"x" * 10)
    mk(R, "same_folder/x.txt", b"x" * 10)
    mk(L, "same_folder/Thumbs.db", b"junk")              # 무시 대상
    os.makedirs(os.path.join(L, "empty_left"))
    return L, R


def run(L, R, **kw):
    return Comparer(L, R, cache_path=None, **kw).run()


def st(res, side, rel):
    return res.results[side][rel].status


def test_path_mode_normal(trees):
    L, R = trees
    res = run(L, R, mode=MatchMode.PATH, level=Level.NORMAL)
    assert st(res, "left", "photos/a.jpg") == Status.SAME
    assert st(res, "left", "photos/b.jpg") == Status.DIFF
    assert st(res, "left", "photos/c.jpg") == Status.DIFF
    assert res.results["left"]["photos/c.jpg"].note == "크기 다름"
    assert st(res, "left", "photos/only_left.jpg") == Status.ONLY
    assert st(res, "right", "docs/only_right.txt") == Status.ONLY
    assert st(res, "left", "moved/m.jpg") == Status.ONLY       # 같은 경로 모드에서는 못 찾음
    assert st(res, "left", "video/big.mp4") == Status.LIKELY   # 부분 해시만 같음
    assert "same_folder/Thumbs.db" not in res.left.files
    assert res.dir_stats["left"]["same_folder"].status == FolderStatus.SAME
    assert res.dir_stats["left"]["photos"].status == FolderStatus.MIXED
    assert res.dir_stats["right"]["docs"].status == FolderStatus.ONLY
    assert res.dir_stats["left"]["empty_left"].status == FolderStatus.EMPTY


def test_precise_detects_middle_change(trees):
    L, R = trees
    res = run(L, R, level=Level.PRECISE)
    assert st(res, "left", "video/big.mp4") == Status.DIFF
    assert st(res, "left", "photos/a.jpg") == Status.SAME


def test_fast_mode_uses_mtime(trees, tmp_path):
    L, R = trees
    mk(R, "photos/a.jpg", b"A" * 100, mtime=T0 + 500)
    res = run(L, R, level=Level.FAST)
    assert st(res, "left", "photos/a.jpg") == Status.CHECK
    assert st(res, "left", "same_folder/x.txt") == Status.LIKELY
    assert st(res, "left", "photos/b.jpg") == Status.LIKELY    # 빠름 모드의 한계 (내용은 안 봄)


def test_name_mode_finds_moved(trees):
    L, R = trees
    res = run(L, R, mode=MatchMode.NAME)
    fr = res.results["left"]["moved/m.jpg"]
    assert fr.status == Status.SAME and fr.matches == ["elsewhere/m.jpg"]
    assert st(res, "right", "elsewhere/m.jpg") == Status.SAME
    assert res.dir_stats["left"]["moved"].status == FolderStatus.SAME


def test_name_mode_picks_best_candidate(tmp_path):
    L, R = str(tmp_path / "L"), str(tmp_path / "R")
    mk(L, "a/IMG_0001.jpg", b"one")
    mk(R, "x/IMG_0001.jpg", b"two")
    mk(R, "y/img_0001.JPG", b"one")
    res = run(L, R, mode=MatchMode.NAME)
    fr = res.results["left"]["a/IMG_0001.jpg"]
    assert fr.status == Status.SAME
    assert fr.matches == ["y/img_0001.JPG"]
    assert "2개 중 1개" in fr.note


def test_copy_suffix_grouping(tmp_path):
    assert name_key("사진 (1).jpg", True) == "사진.jpg"
    assert name_key("사진 - 복사본 (2).JPG", True) == "사진.jpg"
    assert name_key("Report - Copy.docx", True) == "report.docx"
    assert name_key("photo copy 2.png", True) == "photo.png"
    assert name_key("(1).jpg", True) == "(1).jpg"
    assert name_key("사진 (1).jpg", False) == "사진 (1).jpg"
    L, R = str(tmp_path / "L"), str(tmp_path / "R")
    mk(L, "a.jpg", b"same")
    mk(R, "a - 복사본.jpg", b"same")
    assert st(run(L, R, mode=MatchMode.NAME, group_copies=True), "left", "a.jpg") == Status.SAME
    assert st(run(L, R, mode=MatchMode.NAME, group_copies=False), "left", "a.jpg") == Status.ONLY


def test_mtime_tolerance():
    assert compare_mtime(T0, T0 + 2)[0]
    assert compare_mtime(T0, T0 + 3600)[0]
    assert not compare_mtime(T0, T0 + 10)[0]


def test_recheck_upgrades_to_precise(trees):
    L, R = trees
    c = Comparer(L, R, level=Level.NORMAL, cache_path=None)
    res = c.run()
    assert st(res, "left", "video/big.mp4") == Status.LIKELY
    c.recheck(res, {"left": ["video/big.mp4"]})
    assert st(res, "left", "video/big.mp4") == Status.DIFF
    assert st(res, "right", "video/big.mp4") == Status.DIFF   # 상대방도 갱신
    assert res.dir_stats["left"]["video"].status == FolderStatus.MIXED


def test_tree_union_and_status(trees):
    L, R = trees
    res = run(L, R)
    names = {n.name: n for n in res.tree.children}
    assert {"photos", "docs", "moved", "elsewhere", "video", "same_folder", "empty_left"} <= set(names)
    docs = names["docs"]
    assert docs.left is None and docs.right == "docs"
    assert node_status(res, docs, "left") == (None, None, None)
    assert res.tree.children[0].is_dir


def test_hash_cache_reused(trees, tmp_path):
    L, R = trees
    cache = str(tmp_path / "cache" / "h.sqlite3")
    Comparer(L, R, level=Level.PRECISE, cache_path=cache).run()
    assert os.path.exists(cache)
    res = Comparer(L, R, level=Level.PRECISE, cache_path=cache).run()
    assert st(res, "left", "video/big.mp4") == Status.DIFF
    # 대상 폴더에는 아무것도 쓰지 않음
    assert not any(f.endswith(".sqlite3") for _, _, fs in os.walk(L) for f in fs)


def test_cancel(trees):
    L, R = trees
    with pytest.raises(Cancelled):
        Comparer(L, R, cache_path=None, cancel=lambda: True).run()


def test_missing_root(tmp_path):
    res = run(str(tmp_path / "nope"), str(tmp_path / "nope2"))
    assert res.left.errors and not res.left.files


def test_export(trees, tmp_path):
    L, R = trees
    res = run(L, R, mode=MatchMode.NAME)
    out = str(tmp_path / "r.csv")
    n = export_csv(res, out)
    with open(out, encoding="utf-8-sig") as f:
        data = list(csv.reader(f))
    assert len(data) == n + 1
    row = next(r for r in data if r[1] == "moved/m.jpg")
    assert row[3] == "동일(확정)" and "오른쪽:elsewhere/m.jpg" in row[12]
    h = str(tmp_path / "r.html")
    export_html(res, h)
    assert "폴더 비교 결과" in open(h, encoding="utf-8").read()
