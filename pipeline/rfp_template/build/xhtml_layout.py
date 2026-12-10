"""뷰어 XHTML 쪽들 → 줄 목록 [{"line": 글, "tid": 표 번호|None}] + 표 목록 [{nr, nc, w, cells}].

표는 행마다 '│ … │' 한 줄로 줄 목록에 들어가고(tid 로 어느 표인지 표시), 표 모양은 tables[tid] 에 따로 둔다.
칸 서식은 td/p/span 스타일에서: bg 배경, bd 선 [왼, 위, 오른, 아래], va 세로 정렬,
fg 글자 색·b 굵게·sz 글자 크기·ls 자간(칸의 첫 글자 기준), al 가로 정렬(글이 있는 첫 문단 기준). 행 높이는 tr 스타일에서.
"""
import re
from html.parser import HTMLParser

from pipeline.docs.layout import col_widths

VALIGN = {"middle": "c", "bottom": "b"}
ALIGN = {"center": "c", "right": "r"}
STYLE = {"solid": "single", "dotted": "dotted", "dashed": "dashed", "double": "double", "none": "none"}


def cell_style(st: str) -> dict:
    """td style → bg(배경 RRGGBB), bd([왼,위,오른,아래] 각 [선 종류, 굵기 pt, 색] 또는 None=선 없음)
    뷰어의 1.00pt 는 한글의 가는 선(0.12mm)이라 0.5pt 로, 1.50pt 이상은 굵은 선으로"""
    out = {}
    m = re.search(r"vertical-align:\s*(\w+)", st)
    if m and m.group(1) in VALIGN:
        out["va"] = VALIGN[m.group(1)]
    m = re.search(r"background-color:\s*#([0-9a-fA-F]{6})", st)
    if m and m.group(1).upper() != "FFFFFF":
        out["bg"] = m.group(1).upper()
    bd = []
    for side in ("left", "top", "right", "bottom"):
        m = re.search(r"border-" + side + r":\s*(?:#([0-9a-fA-F]{6}))?\s*([\d.]+)pt\s+(\w+)", st)
        if not m or m.group(3) == "none":
            bd.append(None)
            continue
        w = float(m.group(2))
        w = 0.5 if w <= 1.0 else w
        bd.append([STYLE.get(m.group(3), "single"), w, (m.group(1) or "000000").upper()])
    if any(b != ["single", 0.5, "000000"] for b in bd):
        out["bd"] = bd
    return out


class _Page(HTMLParser):
    def __init__(self, tables: list):
        super().__init__()
        self.out, self.buf, self.depth, self.tables = [], [], 0, tables
        self.t = self.row = self.cell = None
        self.spans = []
        self.pstyle = ""

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "table":
            self.depth += 1
            if self.depth == 1:
                self.flush()
                self.t = {"rows": [], "hs": [], "tid": len(self.tables)}
        elif tag == "tr" and self.depth == 1:
            self.row = []
            m = re.search(r"height:\s*([\d.]+)pt", a.get("style") or "")
            self.t["hs"].append(float(m.group(1)) if m else 0.0)
        elif tag == "td" and self.depth == 1:
            m = re.search(r"width:\s*([\d.]+)pt", a.get("style") or "")
            self.cell = {"cs": int(a.get("colspan") or 1), "rs": int(a.get("rowspan") or 1), "parts": [""],
                         "w": float(m.group(1)) if m else 0, **cell_style(a.get("style") or "")}
            self.spans = []
            self.pstyle = ""
        elif tag == "span" and self.depth == 1 and self.cell is not None:
            self.spans.append(a.get("style") or "")
        elif tag == "p" and self.depth == 1 and self.cell is not None:
            self.pstyle = a.get("style") or ""
        elif tag == "br":
            self.add("\n")

    def handle_endtag(self, tag):
        if tag == "p":
            if self.depth == 0:
                self.flush()
            else:
                self.add("\n")
        elif tag == "span" and self.depth == 1 and self.cell is not None and self.spans:
            self.spans.pop()
        elif tag == "td" and self.depth == 1 and self.cell is not None:
            self.row.append(self.cell)
            self.cell = None
        elif tag == "tr" and self.depth == 1 and self.row is not None:
            texts = [self.ctext(c) for c in self.row]
            # 빈 행도 표에는 남김: 빼면 그 행에 걸친 행 병합 칸이 아래 칸과 겹쳐 Word·LibreOffice 에서 칸이 사라짐.
            # 줄 목록(template.py 의 줄 번호 기준)에는 글이 있는 행만
            self.t["rows"].append(self.row)
            if any(texts):
                self.t["text"] = True
                self.out.append(("│ " + " │ ".join(" ".join(x.split()) for x in texts) + " │", self.t["tid"]))
            self.row = None
        elif tag == "table":
            if self.depth == 1 and self.t.get("text"):
                self.tables.append(self.grid(self.t["rows"], self.t["hs"]))
            self.depth -= 1

    @staticmethod
    def ctext(c):
        return "\n".join(" ".join(l.split()) for l in "".join(c["parts"]).split("\n") if l.strip())

    def grid(self, rows, hs):
        occ, cells, nc = set(), [], 0
        for r, row in enumerate(rows):
            c = 0
            for cell in row:
                while (r, c) in occ:
                    c += 1
                for i in range(cell["rs"]):
                    for j in range(cell["cs"]):
                        occ.add((r + i, c + j))
                cells.append({"r": r, "c": c, "rs": cell["rs"], "cs": cell["cs"], "w": cell["w"], "t": self.ctext(cell),
                              **{k: cell[k] for k in ("bg", "bd", "fg", "b", "sz", "ls", "al", "va") if k in cell}})
                c += cell["cs"]
                nc = max(nc, c)
        nr = max([r + 1 for r, _ in occ] or [0])
        w = col_widths(cells, nc)
        h = [round(x, 2) for x in hs[:nr]] + [0.0] * max(0, nr - len(hs))
        return {"nr": nr, "nc": nc, "w": w, "h": h if any(h) else None,
                "cells": [{k: v for k, v in c.items() if k != "w"} for c in cells]}

    def add(self, d):
        if self.depth >= 1 and self.cell is not None:
            self.cell["parts"].append(d)
        elif self.depth == 0:
            self.buf.append(d)

    def handle_data(self, d):
        if self.depth == 1 and self.cell is not None and d.strip() and "txt" not in self.cell:
            self.cell["txt"] = 1   # 칸의 첫 글자 모양 = 칸 글자 색·굵기
            st = " ".join(self.spans)
            m = re.search(r"(?<![-\w])color:\s*#([0-9a-fA-F]{6})", st)
            if m and m.group(1).upper() != "000000":
                self.cell["fg"] = m.group(1).upper()
            if re.search(r"font-weight:\s*bold", st):
                self.cell["b"] = 1
            m = re.search(r"font-size:\s*([\d.]+)pt", st) or re.search(r"font-size:\s*([\d.]+)pt", self.pstyle)
            if m and 1 <= float(m.group(1)) <= 200:
                self.cell["sz"] = float(m.group(1))
            m = re.search(r"letter-spacing:\s*(-?[\d.]+)pt", st)
            if m and float(m.group(1)) and abs(float(m.group(1))) <= 20:
                self.cell["ls"] = float(m.group(1))
            m = re.search(r"text-align:\s*(\w+)", self.pstyle)
            if m and m.group(1) in ALIGN:
                self.cell["al"] = ALIGN[m.group(1)]
        self.add(d.replace("\n", " "))

    def flush(self):
        t = re.sub(r"[ \t \n]+", " ", "".join(self.buf)).strip()
        if t:
            self.out.append((t, None))
        self.buf = []


def convert(pages: list[str]) -> dict:
    """쪽 XHTML 목록 → {"lines": [...], "tables": [...]}"""
    tables, lines = [], []
    for html in pages:
        p = _Page(tables)
        p.feed(html)
        p.flush()
        lines += [{"line": l, "tid": t} for l, t in p.out]
    return {"lines": lines, "tables": tables}
