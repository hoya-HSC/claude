"""비교 결과 내보내기 (CSV: 엑셀용, HTML: 브라우저용)."""
from __future__ import annotations

import csv
import html
import time
from typing import Iterator

from ..core.compare import SIDES, CompareResult, Node, node_status, summary
from ..core.fsutil import fmt_size, fmt_time
from ..core.models import FOLDER_LABEL, LEVEL_LABEL, STATUS_LABEL, FolderStatus, MatchMode, Status

HEADER = [
    "구분", "상대경로", "이름",
    "왼쪽 상태", "왼쪽 크기(바이트)", "왼쪽 수정일", "왼쪽 만든날짜(참고)",
    "오른쪽 상태", "오른쪽 크기(바이트)", "오른쪽 수정일", "오른쪽 만든날짜(참고)",
    "판정 근거", "매칭된 위치",
]


def status_label(st) -> str:
    if st is None:
        return "없음"
    if isinstance(st, FolderStatus):
        return FOLDER_LABEL[st]
    return STATUS_LABEL[st]


def walk(node: Node) -> Iterator[Node]:
    for ch in node.children:
        yield ch
        if ch.is_dir:
            yield from walk(ch)


def rows(result: CompareResult) -> Iterator[list[str]]:
    for node in walk(result.tree):
        row = ["폴더" if node.is_dir else "파일", node.display_rel, node.name]
        notes, matches = [], []
        for side in SIDES:
            st, size, mtime = node_status(result, node, side)
            ctime = None
            rel = node.rel(side)
            if not node.is_dir and rel is not None:
                ctime = result.scan_of(side).files[rel].ctime
                fr = result.results[side].get(rel)
                if fr:
                    notes.append(fr.note)
                    if result.mode == MatchMode.NAME and fr.matches:
                        other = "right" if side == "left" else "left"
                        tag = "오른쪽" if other == "right" else "왼쪽"
                        matches += [f"{tag}:{m}" for m in fr.matches]
            row += [status_label(st), "" if size is None else str(size), fmt_time(mtime), fmt_time(ctime)]
        # 같은 경로 비교에서는 좌우 근거가 같으므로 하나만
        uniq = list(dict.fromkeys(notes))
        row += [" / ".join(uniq), " | ".join(dict.fromkeys(matches))]
        yield row


def export_csv(result: CompareResult, path: str) -> int:
    n = 0
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # BOM: 엑셀에서 한글 깨짐 방지
        w = csv.writer(f)
        w.writerow(HEADER)
        for r in rows(result):
            w.writerow(r)
            n += 1
    return n


_COLOR = {
    "동일(확정)": "#c8e6c9", "동일 추정": "#e8f5e9", "확인 필요": "#fff3c4",
    "이름만 같음": "#ffd8b0", "한쪽에만": "#dbe7ff", "일부 다름": "#ffe8cc",
    "빈 폴더": "#eeeeee", "없음": "#f5f5f5",
}


def summary_lines(result: CompareResult) -> list[str]:
    out = []
    for side, st in summary(result).items():
        tag = "왼쪽" if side == "left" else "오른쪽"
        parts = [
            f"{STATUS_LABEL[s]} {st.counts[s]:,}개({fmt_size(st.bytes_by_status[s])})"
            for s in Status if st.counts[s]
        ]
        out.append(f"{tag}: 파일 {st.file_count:,}개 · " + (" · ".join(parts) or "파일 없음"))
    return out


def export_html(result: CompareResult, path: str) -> int:
    e = html.escape
    lines = [
        "<!doctype html><html lang='ko'><head><meta charset='utf-8'>",
        "<title>폴더 비교 결과</title><style>",
        "body{font-family:'Malgun Gothic',sans-serif;font-size:13px;margin:16px}",
        "table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:3px 6px;text-align:left}",
        "th{background:#333;color:#fff;position:sticky;top:0}td.n{text-align:right}tr.d td{font-weight:bold}",
        "</style></head><body>",
        "<h2>폴더 비교 결과</h2>",
        f"<p>왼쪽: {e(result.left.root)}<br>오른쪽: {e(result.right.root)}<br>",
        f"매칭: {'같은 경로' if result.mode == MatchMode.PATH else '어디서든 같은 이름'} · "
        f"검증: {e(LEVEL_LABEL[result.level])} · 작성: {time.strftime('%Y-%m-%d %H:%M')}</p>",
        "<p>" + "<br>".join(e(s) for s in summary_lines(result)) + "</p>",
        "<table><tr>" + "".join(f"<th>{e(h)}</th>" for h in HEADER if "바이트" not in h)
        + "<th>왼쪽 크기</th><th>오른쪽 크기</th></tr>",
    ]
    n = 0
    for r in rows(result):
        lsize, rsize = r[4], r[8]
        cells = r[:4] + r[5:8] + r[9:]
        tds = []
        for i, c in enumerate(cells):
            style = ""
            if i in (3, 6):
                style = f" style='background:{_COLOR.get(c, '#fff')}'"
            tds.append(f"<td{style}>{e(c)}</td>")
        for s in (lsize, rsize):
            tds.append(f"<td class='n'>{fmt_size(int(s)) if s else ''}</td>")
        cls = " class='d'" if r[0] == "폴더" else ""
        lines.append(f"<tr{cls}>" + "".join(tds) + "</tr>")
        n += 1
    lines.append("</table></body></html>")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return n
