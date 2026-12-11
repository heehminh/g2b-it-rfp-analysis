"""PDF → 표 모양을 살린 글 (layout.py 형식: 보통 줄 + '[[표]]' 줄). pdfplumber 로 쪽의 선을 읽어 표 칸을 찾음.

- 표 찾기 (find_tables): pdfplumber 는 네 변이 다 선으로 닫힌 칸만 칸으로 봄. 공공기관 문서(한글 → Hancom PDF)는
  표 바깥 왼쪽·오른쪽 선이 없는 것이 많아(열린 표) 첫 열·끝 열이 빠지거나 표가 조각남 →
  1차로 찾은 표(와 세로선 없이 양 끝이 같은 가로줄 3개 이상)를 그 표에 닿는 그은 선(가로줄·세로선) 끝까지 넓히고,
  넓힌 테두리에 세로선(과 선이 없는 위·아래에 가로줄)을 더해 2차로 다시 찾음.
  칸이 하나뿐인 상자는 pdfplumber 가 표로 보지 않음 → 그 글은 보통 줄 (쪽 테두리 상자가 쪽 전체를 한 칸으로 삼키지 않음).
- 칸 → 행·열 (grid): 칸 경계 x·y 를 모아 행·열을 정하고 칸마다 몇 행·열을 덮는지(병합)를 셈.
- 칸 안의 표 (_tables, _nest): 따로 찾은 표든 바깥 표 선에 이어진 칸들이든 그 칸의 'tb' 로 (HWPX 와 같은 형식).
- 같은 글자를 비켜 여러 번 찍은 굵은·입체 글씨는 하나로 (_dedupe).
- 표 밖 글: 칸 안 글자를 뺀 나머지를 줄로. 쪽 위·아래 띠에서 여러 쪽에 똑같이 되풀이되는 줄(머리말·꼬리말)과 쪽 번호는 뺌.
- 쪽을 넘는 표: 앞 쪽 마지막이 표이고 다음 쪽 처음이 같은 열 경계의 표이면 한 표로 이음.
  첫 행이 같으면 잇지 않음(_continues).
- 서식 (_style): 칸 배경 'bg'(칸을 덮는 칠한 사각형·도형 중 위에 그린 것, 흰색은 빼고), 칸 글자의 대표 모양
  'b'(굵은 글꼴 이름이거나 겹쳐 찍은 굵은 글씨가 반 넘게)·'fg'(검정이 아닌 색)·'sz'(크기), 가로 정렬 'al'(줄마다 칸 가운데·오른쪽).
  쪽을 넘는 표의 첫 행이 같아도 그 행이 머리글 모양(모든 칸이 배경 또는 굵게)이면 잇고 'hd'(머리글 반복) (_continues).
- 칸 선 'bd' (_strokes, _borders): 쪽에 실제로 그은 선(그은 선·얇게 칠한 사각형·테두리 사각형)에서 칸 네 변마다 선 이름(실선·
  점선·이중선)·굵기·색, 선이 없으면 None. find_tables 가 열린 표에 더한 선은 쓰지 않아 원본에 없는 바깥 선은 없음.
  이중선 = 굵기·양 끝이 같은 선 둘이 1.2~4.5pt 떨어짐. 흰 선도 선(색 칸 사이 흰 구분선). 네 변이 다 보통 가는 검은 선이면 적지 않음(Word 기본선).
  쪽을 넘어 이은 자리의 잘린 변은 선이 없어도 보통 선 (_join).
- 칸 안 부분 모양 'rn' (_extract, _char_look, _underlined): 칸 글을 Table.extract 와 같은 방식(낱말 → 줄)으로 직접 만들며
  글자마다 굵게·기울임(글꼴 이름 또는 기울인 글자 행렬)·밑줄·색·크기. 모양이 둘 이상이면 'rn', 칸 글 대부분이 기울임·밑줄이면
  칸 키 'i'·'u'. 밑줄 = 글자 바로 아래 0.2pt 이상·2pt 넘게 긴 가로 선 (칸 변 자리와 칸 양 끝에 닿는 선, 글자 모양을 그린 가는 선 조각은 뺌).
  자간 'ls' 는 낱말 안 이웃 글자 사이 간격 (_word_spacing).
- 세로 정렬 'va' (_va_votes, _valign): 칸 글 위·아래 빈 곳에서 표 안 가장 작은 빈 곳을 뺀 나머지로 (모듈 함수 설명).
- 확인(2026-12-10, 실제 공공기관 PDF 14건, 저장소에 넣지 않음): 쪽 글자 중 빠진 것 0.09% 이하, 두 번 나온 것 0.06% 이하.
  보통 쪽당 0.2~0.3초.
- 무거운 쪽·시간 상한 (_fast_lines): 그림이나 윤곽선 글자를 아주 작은 선 조각 수만 개로 그린 쪽은 pdfminer 가 읽는 데만
  2~8초 (문서 42: 20쪽 176초). 그 시간은 쪽 내용 스트림 크기에 거의 비례(선 조각 하나 약 32바이트)하고 크기는 0.01초 안에 앎 →
  스트림이 HEAVY_PAGE_BYTES 를 넘는 쪽, 그리고 문서 전체가 MAX_SECONDS 를 넘은 뒤의 쪽은 pdfplumber 로 읽지 않고
  pypdf 글 줄만 (표 없음). 결과는 빈 글이 아니라 저장되므로 다시 만들지 않음.
  실제 문서 42 의 무거운 쪽은 본문이 윤곽선이라 pdfplumber 로도 글자가 거의 안 나왔음.
검색·요구사항 분석용 글(Document.text)은 지금처럼 pypdf 로 따로 만듦 (extract.pdf_to_text).
"""
from __future__ import annotations

import re
import time
from collections import Counter
from pathlib import Path

from . import layout

SNAP = 2.0            # 같은 경계로 볼 거리 (pt)
BAND = 0.08           # 쪽 위·아래 이 비율 안의 줄 = 머리말·꼬리말 후보
HEAVY_PAGE_BYTES = 1_000_000   # 쪽 내용 스트림(폼 XObject 포함)이 이보다 크면 표를 찾지 않음. 보통 쪽 최대 약 0.9MB(1.5초), 무거운 쪽 1~4MB(2~9초)
MAX_SECONDS = 120.0            # 문서 하나에 pdfplumber 로 쓰는 시간 상한. 넘으면 남은 쪽은 글 줄만 (보통 151쪽 문서 약 42초)
MAX_CELLS = 20000     # docx_export.MAX_TABLE_CELLS 와 같게 (잘못 읽은 거대한 표 막기)


def _edge(x: float, top: float, bottom: float) -> dict:
    return {"x0": x, "x1": x, "top": top, "bottom": bottom, "width": 0, "height": bottom - top,
            "orientation": "v", "object_type": "line", "doctop": top}


def _hedge(y: float, x0: float, x1: float) -> dict:
    return {"x0": x0, "x1": x1, "top": y, "bottom": y, "width": x1 - x0, "height": 0,
            "orientation": "h", "object_type": "line", "doctop": y}


def find_tables(page) -> list:
    """쪽의 표 (pdfplumber Table). 바깥 세로선이 없는 열린 표도 (모듈 설명)"""
    first = page.find_tables()
    # 넓힐 때는 그은 선만 씀: 칠하기만 한 상자(칸 배경·표지 제목 그림자)의 가장자리를 따라가면 옆 그림자까지 표가 됨
    drawn = [e for e in page.edges if e.get("stroke", True)]
    H = [e for e in drawn if e["orientation"] == "h" and e["width"] > 20]
    V = [e for e in drawn if e["orientation"] == "v" and e["height"] > 5]
    boxes = [list(t.bbox) for t in first]

    def used(line):
        return any(b[1] - 2 <= line["top"] <= b[3] + 2 and line["x0"] < b[2] and line["x1"] > b[0] for b in boxes)

    groups: dict = {}   # 세로선 없이 가로줄만 있는 표: 양 끝이 같은 긴 가로줄 3개 이상
    for line in H:
        if line["width"] > 150 and not used(line):
            groups.setdefault((round(line["x0"] / 4), round(line["x1"] / 4)), []).append(line)
    for lines in groups.values():
        tops = sorted({round(line["top"]) for line in lines})
        if len(tops) >= 3:
            boxes.append([min(line["x0"] for line in lines), tops[0], max(line["x1"] for line in lines), tops[-1]])
    if not boxes:
        return []
    extra, extra_h = [], []
    for b in boxes:   # 표에 닿는 가로줄·세로선 끝까지 넓힘
        for _ in range(10):
            before = list(b)
            for line in H:
                if b[1] - 2 <= line["top"] <= b[3] + 2 and line["x0"] <= b[2] + 3 and line["x1"] >= b[0] - 3:
                    b[0], b[2] = min(b[0], line["x0"]), max(b[2], line["x1"])
            for line in V:
                if b[0] - 2 <= line["x0"] <= b[2] + 2 and line["top"] <= b[3] + 3 and line["bottom"] >= b[1] - 3:
                    b[1], b[3] = min(b[1], line["top"]), max(b[3], line["bottom"])
            if b == before:
                break
        extra += [_edge(b[0], b[1], b[3]), _edge(b[2], b[1], b[3])]
        # 위·아래에 선이 없으면 닫음: 다음 쪽으로 이어지는 표는 마지막 행 아래 선이 없어 그 행이 칸이 되지 않음.
        # 선이 있으면 더하지 않음 (그림자 상자에 더하면 상자와 그림자 사이가 칸으로 잘림)
        for y in (b[1], b[3]):
            if not any(abs(line["top"] - y) <= 2 and line["x0"] <= b[0] + 3 and line["x1"] >= b[2] - 3 for line in H):
                extra_h.append(_hedge(y, b[0], b[2]))
    return page.find_tables({"explicit_vertical_lines": extra, "explicit_horizontal_lines": extra_h})


def _dedupe(page):
    """같은 글자를 조금씩 비켜 여러 번 찍은 것(한글 PDF 의 굵은 글씨·입체 글씨)을 하나만 남긴 쪽.
    pdfplumber dedupe_chars 는 바로 앞 글자와만 견줘서, 0.12pt 씩 12번 비켜 찍은 입체 제목('Ⅲ 제안서 관련사항')은
    '제제안안서서'로 남음 → 처음 남긴 글자와 견줌"""
    kept: dict = {}
    drop = set()
    for c in page.chars:
        key = (c["text"], round(c["size"], 1))
        bucket = round(c["top"] / 4)
        first = next((k for b in (bucket - 1, bucket, bucket + 1) for k in kept.get(key + (b,), ())
                      if abs(c["x0"] - k["x0"]) <= 1.6 and abs(c["top"] - k["top"]) <= 1.6), None)
        if first is not None:
            drop.add(id(c))
            first["dup"] = True   # 겹쳐 찍은 굵은 글씨 (_style 의 'b')
        else:
            kept.setdefault(key + (bucket,), []).append(c)
    return page.filter(lambda o: id(o) not in drop) if drop else page


def _cluster(values: list[float]) -> list[float]:
    out: list[float] = []
    for v in sorted(values):
        if not out or v - out[-1] > SNAP:
            out.append(v)
    return out


def grid(bboxes: list[tuple]) -> tuple[int, int, list[dict], list[float], list[float]]:
    """칸 bbox (x0, top, x1, bottom) 목록 → (행 수, 열 수, 칸 [{r, c, rs, cs, i(입력 순서)}], 열 경계 x, 행 경계 y)"""
    xs = _cluster([b[0] for b in bboxes] + [b[2] for b in bboxes])
    ys = _cluster([b[1] for b in bboxes] + [b[3] for b in bboxes])

    def at(arr, v):
        return min(range(len(arr)), key=lambda i: abs(arr[i] - v))

    cells, taken = [], set()
    for i, b in enumerate(bboxes):
        r0, r1, c0, c1 = at(ys, b[1]), at(ys, b[3]), at(xs, b[0]), at(xs, b[2])
        if r1 <= r0 or c1 <= c0 or (r0, c0) in taken:
            continue   # 너무 얇은 칸(겹선 사이) · 같은 자리 칸
        taken.add((r0, c0))
        cells.append({"r": r0, "c": c0, "rs": r1 - r0, "cs": c1 - c0, "i": i})
    return max(len(ys) - 1, 0), max(len(xs) - 1, 0), cells, xs, ys


def _tables(t, H: list = ()) -> list[dict]:
    """pdfplumber Table → [{'nr','nc','cells','xs','ys','bbox','top','bottom'}] (칸 글, 칸 'bb' = 칸 bbox 는 잠시).
    선이 바깥 표와 이어진 칸 안의 표는 pdfplumber 가 큰 칸과 그 안의 작은 칸을 함께 돌려줌(글이 두 번) →
    큰 칸 안의 칸들은 따로 표로 떼어 냄 (_nest 가 그 칸의 안쪽 표로 넣음)"""
    boxes = _extract(t, H)
    inner = {i for i, (b, *_) in enumerate(boxes)
             if any(j != i and _inside(b, o, 1) and not _inside(o, b, 1) for j, (o, *_) in enumerate(boxes))}
    groups = [[x for i, x in enumerate(boxes) if i not in inner]]
    for i, (b, *_) in enumerate(boxes):   # 칸을 품은 큰 칸마다 그 안의 칸들
        if i not in inner:
            sub = [x for j, x in enumerate(boxes) if j in inner and _inside(x[0], b, 1)]
            if sub:
                groups.append(sub)
    out = []
    for group in groups:
        nr, nc, cells, xs, ys = grid([x[0] for x in group])
        if not cells or nr * nc > MAX_CELLS:
            continue
        for c in cells:
            c["bb"], c["t"], rn, slant = group[c.pop("i")]   # slant: 칸 대표 기울임·밑줄·자간
            c.update(slant)
            if rn:
                c["rn"] = rn
        box = (xs[0], ys[0], xs[-1], ys[-1])
        out.append({"nr": nr, "nc": nc, "cells": cells, "xs": xs, "ys": ys, "bbox": box, "top": box[1], "bottom": box[3]})
    return out


BOLD_FONT = re.compile(r"bold|black|heavy|extrabold|demibold|semibold", re.I)
ITALIC_FONT = re.compile(r"italic|oblique", re.I)
FONT_SIZES = (4.0, 40.0)


def _extract(t, H: list = ()) -> list[tuple]:
    """pdfplumber Table → 칸마다 (bbox, 칸 글, 'rn' 부분 모양 또는 None). 칸 글은 Table.extract 와 같게 만듦
    (칸 가운데 점이 든 글자 → 낱말 → 줄. pdfplumber extract_text 의 layout 없는 방식) — 글자마다 모양을 알기 위해 직접 함.
    H = 쪽의 가로 선(_strokes): 칸 안에서 글자 바로 아래 그은 짧은 선 = 밑줄 (_underlined)"""
    from pdfplumber.utils.text import DEFAULT_Y_TOLERANCE, WordExtractor, cluster_objects, get_line_cluster_key

    def inside(ch, bb):
        v, h = (ch["top"] + ch["bottom"]) / 2, (ch["x0"] + ch["x1"]) / 2
        return bb[0] <= h < bb[2] and bb[1] <= v < bb[3]

    chars = t.page.chars
    # 밑줄 후보: 표 안 가로 선 중 2pt 넘게 길고(그림을 그린 선 조각 수천 개는 빠짐) 칸 위·아래 변 자리(± 1pt)가 아니고
    # 흰색이 아닌 것 (표마다 한 번)
    from bisect import bisect_left
    edges = sorted({round(y, 1) for b in t.cells for y in (b[1], b[3])})
    box = t.bbox
    H = [s for s in H if box[1] < s[0] < box[3] and s[2] > box[0] and s[1] < box[2] and s[4] != "FFFFFF" and s[2] - s[1] > 2 and s[3] >= 0.2
         and not any(abs(s[0] - e) <= 1.0 for e in edges[max(bisect_left(edges, s[0] - 1.0) - 1, 0):bisect_left(edges, s[0] + 1.0) + 1])]
    hk = [s[0] for s in H]
    out = []
    for row in t.rows:
        row_chars = [ch for ch in chars if inside(ch, row.bbox)]
        for b in row.cells:
            if b is None:
                continue
            mine = [ch for ch in row_chars if inside(ch, b)]
            if not mine:
                out.append((tuple(b), "", None, {}))
                continue
            under = _underlined(mine, b, H, hk) if H else set()
            ex = WordExtractor()
            words = ex.extract_words(mine, return_chars=True)
            lines = cluster_objects(words, get_line_cluster_key(ex.line_dir), DEFAULT_Y_TOLERANCE)
            spacing = _word_spacing([w for line in lines for w in line])
            pieces: list[tuple] = []
            for i, line in enumerate(lines):
                if i:
                    pieces.append(("\n", None))
                for j, w in enumerate(line):
                    if j:
                        pieces.append((" ", None))
                    ls = spacing.get(id(w))
                    look = lambda ch: {**_char_look(ch, id(ch) in under), **({"ls": ls} if ls else {})}
                    if "".join(ch["text"] for ch in w["chars"]) == w["text"]:
                        pieces += [(ch["text"], look(ch)) for ch in w["chars"]]
                    else:   # 합자를 풀어 쓴 낱말 등: 낱말 전체를 첫 글자 모양으로
                        pieces.append((w["text"], look(w["chars"][0]) if w["chars"] else None))
            text = _clean("".join(x[0] for x in pieces))
            looks = [x[1] for x in pieces if x[1] is not None]
            slant = {k: 1 for k in ("i", "u") if sum(1 for lk in looks if lk.get(k)) * 2 > len(looks)}   # 칸 대표 기울임·밑줄
            common = Counter(lk.get("ls") for lk in looks).most_common(1)
            if common and common[0][0] and common[0][1] * 2 > len(looks):   # 칸 대표 자간 (부분 모양이 없을 때 Word 가 씀)
                slant["ls"] = common[0][0]
            out.append((tuple(b), text, layout.make_runs(pieces, text), slant))
    return out


LS_STEP = 0.05     # 자간 단위 (Word 는 1/20 pt)
LS_MIN = 0.08      # 이보다 작은 간격은 자간 없음 (라틴 글자 커닝·좌표 반올림 흔들림 ±0.05)


def _word_spacing(words: list) -> dict:
    """칸 낱말마다 자간 pt {id(낱말): 값, 0 이면 없음}. PDF 글자 상자 너비는 글자 폭뿐이라(자간 Tc 는 다음 글자 위치에 더해짐)
    낱말 안 이웃 글자 사이 간격(다음 x0 - 이 x1)이 곧 자간.
    - 칸에 한글끼리 간격이 있으면 그것만 셈(고정 폭·커닝 없음. 한글 문서 자간도 한글 값). 한글 없는 낱말('1.'·숫자·영문)은 이웃 값.
      한글이 없는 칸은 모든 간격.
    - 한글 PDF 는 글자 위치를 약 0.12pt 단위로 찍어 같은 자간 -0.64 가 -0.6·-0.6·-0.72 로 나옴 → 칸의 간격을 무리로 나누고
      (0.13pt 넘게 벌어진 곳에서) 낱말은 그 평균에 가장 가까운 무리의 평균 (부분이 낱말마다 잘게 나뉘지 않게).
    - 0.05pt(Word 단위)로 반올림, 0.08pt 미만은 없음. 기울인 글자(상자가 기운 만큼 넓음) 사이는 셈하지 않음.
    간격이 없는 낱말(글자 하나 등)은 앞 낱말(맨 앞이면 처음 정한 낱말) 값"""
    def hangul(c):
        return "가" <= c <= "힣"

    pairs = {id(w): [(w["chars"][i], w["chars"][i + 1]) for i in range(len(w["chars"]) - 1)
                     if not (_skewed(w["chars"][i]) or _skewed(w["chars"][i + 1]))] for w in words}
    gap = lambda a, b: b["x0"] - a["x1"]
    han = {k: [gap(a, b) for a, b in v if hangul(a["text"]) and hangul(b["text"])] for k, v in pairs.items()}
    use = han if any(han.values()) else {k: [gap(a, b) for a, b in v] for k, v in pairs.items()}
    every = [g for v in use.values() for g in v]
    if not every:
        return {}
    # 간격 무리: 정렬해 0.13pt 넘게 벌어진 곳에서 나눔 (같은 자간의 0.12pt 흔들림은 한 무리). 낱말은 가장 가까운 무리 평균으로
    every.sort()
    groups = [[every[0]]]
    for g in every[1:]:
        if g - groups[-1][-1] > 0.13:
            groups.append([])
        groups[-1].append(g)
    centers = [sum(x) / len(x) for x in groups]

    def step(v):
        v = round(v / LS_STEP) * LS_STEP
        return 0 if abs(v) < LS_MIN else round(v, 2)
    out = {}
    for w in words:
        g = use.get(id(w))
        if g:
            mean = sum(g) / len(g)
            out[id(w)] = step(min(centers, key=lambda c: abs(c - mean)))
    last = None
    for w in words:   # 간격 없는 낱말: 앞 낱말 값
        if id(w) in out:
            last = out[id(w)]
        elif last is not None:
            out[id(w)] = last
    first = next((out[id(w)] for w in words if id(w) in out), 0)
    return {id(w): out.get(id(w), first) for w in words}


def _underlined(chars: list, bb, H: list, hk: list) -> set:
    """밑줄 그은 글자 id: 글자 아래쪽(글자 bottom 위 0.3·아래 0.25 글자 크기 안)에 글자 너비 반 넘게 겹치는 가로 선.
    H = 밑줄 후보 선(칸 변 자리 선은 _extract 가 뺌), hk = 그 위치. 칸 양 끝에 닿는 선은 칸 선이라 뺌"""
    from bisect import bisect_left, bisect_right
    lines = [s for s in H[bisect_right(hk, bb[1]):bisect_left(hk, bb[3])] if s[2] > bb[0] and s[1] < bb[2]
             and not (s[1] <= bb[0] + 1.5 and s[2] >= bb[2] - 1.5)]
    if not lines:
        return set()
    keys = [s[0] for s in lines]
    out = set()
    for ch in chars:
        size, w = ch["size"], ch["x1"] - ch["x0"]
        if any(min(s[2], ch["x1"]) - max(s[1], ch["x0"]) > w * 0.5
               for s in lines[bisect_left(keys, ch["bottom"] - 0.3 * size):bisect_right(keys, ch["bottom"] + 0.25 * size)]):
            out.add(id(ch))
    return out


def _skewed(ch) -> bool:
    """글자 행렬이 기울어짐 (한글 PDF 의 기울임: 글꼴을 비스듬히 그림)"""
    m = ch.get("matrix") or (1, 0, 0, 1, 0, 0)
    return bool(m[3]) and abs(m[1]) < 0.01 and abs(m[2] / m[3]) > 0.1


def _char_look(ch, under: bool = False) -> dict:
    """글자 하나의 모양 (layout.RUN_KEYS 중 b·i·u·fg·sz): 칸 대표 모양(_style)과 같은 기준.
    기울임 = 글꼴 이름(Italic·Oblique) 또는 글자 행렬이 기울어짐(한글 PDF 는 글꼴을 비스듬히 그려 기울임)"""
    look = {}
    if ch.get("dup") or BOLD_FONT.search(ch.get("fontname") or ""):
        look["b"] = 1
    if ITALIC_FONT.search(ch.get("fontname") or "") or _skewed(ch):
        look["i"] = 1
    if under:
        look["u"] = 1
    fg = _hex(ch.get("non_stroking_color"))
    if fg and fg != "000000":
        look["fg"] = fg
    sz = round(ch["size"] * 2) / 2
    if FONT_SIZES[0] <= sz <= FONT_SIZES[1]:
        look["sz"] = sz
    return look


def _hex(color) -> str | None:
    """pdfplumber 색 (회색 (g,)·RGB·CMYK 튜플, 또는 숫자) → 'RRGGBB'. 무늬(이름) 등 모르는 것은 None"""
    if isinstance(color, (int, float)):
        color = (color,)
    if not isinstance(color, (tuple, list)) or not all(isinstance(v, (int, float)) for v in color):
        return None
    if len(color) == 1:
        rgb = (color[0],) * 3
    elif len(color) == 3:
        rgb = tuple(color)
    elif len(color) == 4:
        c, m, y, k = color
        rgb = ((1 - c) * (1 - k), (1 - m) * (1 - k), (1 - y) * (1 - k))
    else:
        return None
    return "".join(f"{max(0, min(255, round(v * 255))):02X}" for v in rgb)


def _fills(page) -> list[tuple]:
    """칠한 사각형·도형 [(bbox, 'RRGGBB')] (그린 차례 = 뒤가 위)"""
    out = []
    for o in page.rects + page.curves:
        if o.get("fill"):
            color = _hex(o.get("non_stroking_color"))
            if color:
                out.append(((o["x0"], o["top"], o["x1"], o["bottom"]), color))
    return out


THIN = ["single", 0.5, "000000"]   # 보통 표 선 → 'bd' 로 적지 않음 (extract.THIN 과 같음)
THICK_PT = 0.8      # 이보다 굵으면 굵기를 그대로. 실제 선: 가는 선 0.36·0.48·0.5 / 굵은 선 1.08(한글 0.4mm)·1.1·1.35·1.44
LINE_MAX = 2.5      # 칠한 사각형이 이보다 얇으면 선으로 봄


def _dash_kind(dash, lw: float) -> str:
    """pdfplumber dash ((배열, 시작), 없으면 None) → Word 선 이름. 빈 배열 '([], 0)'(한글 PDF 의 실선)도 실선"""
    arr = dash[0] if isinstance(dash, (tuple, list)) and dash and isinstance(dash[0], (tuple, list)) else None
    if not arr or not any(arr):
        return "single"
    return "dotted" if arr[0] <= max(1.0, lw * 1.5) else "dashed"


def _strokes(page) -> tuple[list, list]:
    """쪽에 실제로 그은 선 (가로, 세로): [(위치, 시작, 끝, 굵기, 'RRGGBB', 선 이름, 그린 차례)] 위치 순.
    find_tables 가 열린 표에 더한 선(_edge·_hedge)은 없음 → 원본에 없는 바깥 선은 'bd' 에서 선 없음.
    흰 선도 그대로: 실제 PDF 의 흰 선은 모두 칠한 칸 위의 구분선(남색 머리글 사이 등)이었고 다른 선을 지운 것은 없었음"""
    H, V = [], []
    for i, o in enumerate(page.lines):
        lw = float(o.get("linewidth") or 0)
        look = (lw, _hex(o.get("stroking_color")) or "000000", _dash_kind(o.get("dash"), lw), i)
        if abs(o["bottom"] - o["top"]) < 0.5:
            H.append(((o["top"] + o["bottom"]) / 2, o["x0"], o["x1"]) + look)
        elif abs(o["x1"] - o["x0"]) < 0.5:
            V.append(((o["x0"] + o["x1"]) / 2, o["top"], o["bottom"]) + look)
    n = len(page.lines)
    for i, o in enumerate(page.rects, n):
        w, h = o["x1"] - o["x0"], o["bottom"] - o["top"]
        if o.get("fill") and not o.get("stroke") and min(w, h) < LINE_MAX:   # 얇게 칠한 사각형 = 선
            look = (min(w, h), _hex(o.get("non_stroking_color")) or "000000", "single", i)
            if w >= h:
                H.append(((o["top"] + o["bottom"]) / 2, o["x0"], o["x1"]) + look)
            else:
                V.append(((o["x0"] + o["x1"]) / 2, o["top"], o["bottom"]) + look)
        elif o.get("stroke"):   # 테두리를 그은 사각형: 네 변
            lw = float(o.get("linewidth") or 0)
            look = (lw, _hex(o.get("stroking_color")) or "000000", _dash_kind(o.get("dash"), lw), i)
            H += [(o["top"], o["x0"], o["x1"]) + look, (o["bottom"], o["x0"], o["x1"]) + look]
            V += [(o["x0"], o["top"], o["bottom"]) + look, (o["x1"], o["top"], o["bottom"]) + look]
    return sorted(H), sorted(V)


def _side(lines: list, keys: list, pos: float, a: float, b: float, tol: float) -> list | None:
    """칸 한 변(위치 pos, a~b)의 선: [선 이름, 굵기, 색] 또는 None(선 없음).
    pos ± tol 안에서 그 변을 반 넘게 덮는 선들. 위치가 1.2~4.5pt 떨어진 두 선이면 이중선(LibreOffice 는 두 줄로 그림)"""
    from bisect import bisect_left, bisect_right
    near = [s for s in lines[bisect_left(keys, pos - tol):bisect_right(keys, pos + tol)]
            if min(s[2], b) - max(s[1], a) > 0]
    span = max(b - a, 0.1)
    if not near or sum(min(s[2], b) - max(s[1], a) for s in near) < span * 0.5:
        return None
    best = max(near, key=lambda s: (min(s[2], b) - max(s[1], a) > span * 0.5, s[6]))   # 변을 덮는 것 중 나중에 그린 것
    kind, lw = best[5], best[3]
    # 이중선: 굵기·양 끝이 같은 다른 선 (굵기·길이가 다른 선이 가까이 있는 것은 다른 표·상자의 선)
    if any(1.2 <= abs(s[0] - best[0]) <= 4.5 and abs(s[3] - lw) <= max(lw, s[3]) * 0.25 and s[4] == best[4]
           and abs(s[1] - best[1]) <= 5 and abs(s[2] - best[2]) <= 5 for s in near):
        kind = "double"
    return [kind, 0.5 if lw < THICK_PT else round(lw, 2), best[4]]


def _borders(bb: tuple, strokes: tuple) -> list | None:
    """칸 bbox → 'bd' [왼, 위, 오른, 아래]. 네 변이 모두 보통 선(THIN)이면 None (Word 표 기본선)"""
    H, V, hk, vk = strokes
    tol = max(1.0, min(3.5, (bb[3] - bb[1]) / 3, (bb[2] - bb[0]) / 3))
    bd = [_side(V, vk, bb[0], bb[1], bb[3], tol), _side(H, hk, bb[1], bb[0], bb[2], tol),
          _side(V, vk, bb[2], bb[1], bb[3], tol), _side(H, hk, bb[3], bb[0], bb[2], tol)]
    return None if all(s == THIN for s in bd) else bd


def _style(table: dict, chars: list[dict], fills: list[tuple], skip: list[tuple], strokes: tuple | None = None) -> None:
    """표 칸마다 'bg'·'b'·'fg'·'sz'·'al'·'bd' 와 세로 정렬을 정할 '_g' (모듈 설명 '서식'). skip = 표 안의 다른(안쪽) 표 bbox:
    그 글자는 셈하지 않음. strokes = (_strokes 의 가로, 세로, 가로 위치, 세로 위치).
    글자는 가운데 점이 든 칸에 한 번만 나눔 (칸마다 쪽 글자를 다 훑으면 큰 표가 많은 PDF 가 3~4배 느려짐)"""
    from bisect import bisect_right
    box, xs, ys = table["bbox"], table["xs"], table["ys"]
    at = {}
    for c in table["cells"]:
        for r in range(c["r"], c["r"] + c["rs"]):
            for k in range(c["c"], c["c"] + c["cs"]):
                at[(r, k)] = c
    own: dict[int, list] = {}
    for ch in chars:
        cx, cy = _center(ch)
        if not (box[0] - 1 <= cx <= box[2] + 1 and box[1] - 1 <= cy <= box[3] + 1) or not ch["text"].strip():
            continue
        if any(k[0] - 1 <= cx <= k[2] + 1 and k[1] - 1 <= cy <= k[3] + 1 for k in skip):
            continue
        c = at.get((min(max(bisect_right(ys, cy) - 1, 0), table["nr"] - 1), min(max(bisect_right(xs, cx) - 1, 0), table["nc"] - 1)))
        if c is not None:
            own.setdefault(id(c), []).append(ch)
    # 표보다 크게 벗어나지 않는 칠만 (쪽 전체 배경 상자는 빼고)
    near = [(b, col) for b, col in fills
            if b[0] >= box[0] - 6 and b[1] >= box[1] - 6 and b[2] <= box[2] + 6 and b[3] <= box[3] + 6]
    for c in table["cells"]:
        bb = c["bb"]
        cx, cy = (bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2
        bg = next((col for b, col in reversed(near) if b[0] - 1 <= cx <= b[2] + 1 and b[1] - 1 <= cy <= b[3] + 1), None)
        if bg and bg != "FFFFFF":
            c["bg"] = bg
        if strokes is not None:
            bd = _borders(bb, strokes)
            if bd:
                c["bd"] = bd
        mine = own.get(id(c))
        if not mine:
            continue
        if not any(_inside(k, bb, 1) for k in skip):   # 안쪽 표가 든 칸은 글 위치로 세로 정렬을 알 수 없음
            c["_g"] = (min(ch["top"] for ch in mine) - bb[1], bb[3] - max(ch["bottom"] for ch in mine),
                       max(ch["size"] for ch in mine))
        n = len(mine)
        if sum(1 for ch in mine if ch.get("dup") or BOLD_FONT.search(ch.get("fontname") or "")) * 2 > n:
            c["b"] = 1
        fg, k = Counter(_hex(ch.get("non_stroking_color")) for ch in mine).most_common(1)[0]
        if fg and fg != "000000" and k * 2 > n:
            c["fg"] = fg
        sz = Counter(round(ch["size"] * 2) / 2 for ch in mine).most_common(1)[0][0]
        if FONT_SIZES[0] <= sz <= FONT_SIZES[1]:
            c["sz"] = sz
        al = _align(mine, bb)
        if al:
            c["al"] = al


def _align(chars: list[dict], bb: tuple) -> str | None:
    """칸 글의 가로 정렬: 줄마다 왼쪽·오른쪽 빈 곳을 봄. 모든 줄이 가운데면 'c', 모두 오른쪽에 붙고 왼쪽이 비면 'r'.
    줄이 칸을 거의 채우면 판단하지 않음 (왼쪽 정렬·양쪽 정렬은 Word 기본)"""
    rows: dict = {}
    for ch in chars:
        rows.setdefault(round((ch["top"] + ch["bottom"]) / 2 / 3), []).append(ch)
    width = bb[2] - bb[0]
    kinds = set()
    for row in rows.values():
        left, right = min(ch["x0"] for ch in row) - bb[0], bb[2] - max(ch["x1"] for ch in row)
        if left + right < max(6.0, width * 0.08):
            kinds.add("full")
        elif abs(left - right) <= max(3.0, width * 0.06):
            kinds.add("c")
        elif right <= 6 and left > right + 6:
            kinds.add("r")
        else:
            kinds.add("l")
    kinds.discard("full")
    return kinds.pop() if len(kinds) == 1 and kinds <= {"c", "r"} else None


def _inside(inner, outer, tol: float = 2.0) -> bool:
    return (inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol
            and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol)


def _center(o) -> tuple[float, float]:
    return (o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2


def _nest(tables: list[dict], chars: list[dict]) -> list[dict]:
    """칸 안의 표: pdfplumber 는 바깥 표와 따로 돌려주고 바깥 칸 글에도 안쪽 표 글이 들어 있어 글이 두 번 나옴 →
    안쪽 표를 그 칸의 'tb'(layout.inner_tables) 로 옮기고, 칸 글은 표 위 글 + inner_text + 표 아래 글로 다시 만듦
    (HWPX 와 같은 방식). 반환: 맨 바깥 표들"""
    from pdfplumber.utils import extract_text

    area = lambda t: (t["bbox"][2] - t["bbox"][0]) * (t["bbox"][3] - t["bbox"][1])
    order = sorted(tables, key=area)
    kids: dict[int, list[dict]] = {}
    top_level = []
    for i, t in enumerate(order):
        parent = next((p for p in order[i + 1:] if _inside(t["bbox"], p["bbox"])), None)
        if parent is None:
            top_level.append(t)
        else:
            kids.setdefault(id(parent), []).append(t)
    for t in order:   # 작은 표부터 (안쪽 표 안의 표가 먼저 정리됨)
        for c in t["cells"]:
            mine = sorted((k for k in kids.get(id(t), []) if _inside(k["bbox"], c["bb"])), key=lambda k: k["top"])
            if not mine:
                continue
            own = [ch for ch in chars if _inside((ch["x0"], ch["top"], ch["x1"], ch["bottom"]), c["bb"], 1)
                   and not any(_inside((ch["x0"], ch["top"], ch["x1"], ch["bottom"]), k["bbox"], 1) for k in mine)]
            parts, tb, start = [], [], float("-inf")
            for k in mine:
                parts.append(_clean(extract_text([ch for ch in own if start <= _center(ch)[1] < k["top"]])))
                sub = layout.decode(_encode(k))
                at = sum(len(p.split("\n")) for p in parts if p)
                parts.append(layout.inner_text(sub["cells"]))
                if parts[-1]:
                    tb.append({"at": at, "tbl": sub})
                start = k["bottom"]
            parts.append(_clean(extract_text([ch for ch in own if _center(ch)[1] >= start])))
            c["t"] = "\n".join(p for p in parts if p)
            c.pop("rn", None)   # 글을 안쪽 표 줄로 다시 만들었으므로 부분 모양은 맞지 않음
            if tb:
                c["tb"] = tb
    return sorted(top_level, key=lambda t: t["top"])


def _clean(s: str) -> str:
    return "\n".join(" ".join(line.split()) for line in s.split("\n")).strip()


PAGE_NO = re.compile(r"^[-–—(]?\s*(\d{1,4}|[ivxlcIVXLCⅰ-ⅹⅠ-Ⅹ]{1,6})\s*[-–—)]?$|^\d{1,4}\s*/\s*\d{1,4}$")


def _rows(table: dict) -> list[list[str]]:
    """행마다 [칸 글] (행 시작 칸만, 병합으로 덮인 자리는 빠짐) — 머리글 반복 비교용"""
    rows: list[list] = [[] for _ in range(table["nr"])]
    for c in sorted(table["cells"], key=lambda c: (c["r"], c["c"])):
        rows[c["r"]].append((c["c"], c["cs"], c["rs"], c["t"]))
    return rows


def _same_cols(a: dict, b: dict) -> bool:
    return len(a["xs"]) == len(b["xs"]) and all(abs(x - y) <= SNAP * 1.5 for x, y in zip(a["xs"], b["xs"]))


def _continues(a: dict, b: dict) -> bool:
    """b(다음 쪽 첫 표)가 a(앞 쪽 마지막 표)의 이어짐인가: a 가 쪽 아래까지, b 가 쪽 위부터, 열 경계가 같고,
    b 첫 행이 a 첫 행과 다름. 첫 행이 같으면 '머리글 반복'인지 같은 모양의 다른 표(요구사항 표가 쪽마다 하나씩)인지
    가릴 수 없어 잇지 않음 → 이으면 둘째 표의 첫 행을 머리글로 잘못 빼게 됨 (실제 PDF 에서 25행이 빠졌음)"""
    rows_a, rows_b = _rows(a), _rows(b)
    return (a["bottom"] > a["ph"] * (1 - 2 * BAND) and b["top"] < b["ph"] * 2 * BAND and _same_cols(a, b)
            and bool(rows_a) and bool(rows_b) and (rows_a[0] != rows_b[0] or _repeat_head(a, b)))


def _repeat_head(a: dict, b: dict) -> bool:
    """b 첫 행이 a 의 머리글 반복인가: 첫 행이 같고, 칸이 둘 이상이며 행 병합·빈칸 없이 모든 칸이 머리글 모양(배경 또는 굵게).
    요구사항 표(쪽마다 하나씩, 첫 행 '요구사항 번호 │ SFR-002' 도 칠함)는 항목 이름 칸('요구사항 명'·'요구사항 분류' …)을
    칠해 두고 본문 행마다 되풀이함 → b 본문에 a 본문과 같은 칠한 칸이 있으면 새 표(새 요구사항)로 보고 잇지 않음.
    (실제 PDF 791·860·902 에서 서로 다른 요구사항 둘이 한 표로 붙고 둘째 요구사항의 번호 행이 빠졌었음)"""
    head = [c for c in a["cells"] if c["r"] == 0]
    if not (len(head) >= 2 and all(c.get("rs", 1) == 1 and c["t"] and (c.get("bg") or c.get("b")) for c in head)):
        return False

    def labels(t):
        return {c["t"] for c in t["cells"] if c["r"] > 0 and c["t"] and (c.get("bg") or c.get("b"))}
    return not (labels(a) & labels(b))


def _cut_side(c: dict, i: int) -> None:
    """쪽이 넘어가며 잘린 칸 변(i: 1 위, 3 아래): 선이 없으면 이은 표 가운데가 비지 않게 보통 선, 세로 정렬 판단에서 뺌"""
    c["_cut"] = 1
    bd = c.get("bd")
    if bd and bd[i] is None:
        bd[i] = list(THIN)
        if all(s == THIN for s in bd):
            del c["bd"]


def _join(a: dict, b: dict) -> None:
    """b(다음 쪽에 이어진 표)를 a 아래에 붙임. b 첫 행이 머리글 반복이면 빼고 a 에 'hd' (Word 가 쪽마다 다시 보여 줌)"""
    skip = 1 if _rows(a)[0] == _rows(b)[0] else 0
    if skip:
        a["hd"] = 1
    for c in a["cells"]:
        if c["r"] + c["rs"] == a["nr"]:
            _cut_side(c, 3)
    for c in b["cells"]:
        if c["r"] == skip:
            _cut_side(c, 1)
        if c["r"] >= skip:
            a["cells"].append({**c, "r": c["r"] - skip + a["nr"]})
    ys = b["ys"][skip:]
    a["ys"] = a["ys"] + [y - ys[0] + a["ys"][-1] for y in ys[1:]]
    a["nr"] += b["nr"] - skip


def _va_votes(cells: list[dict]) -> dict:
    """칸 글 위·아래 빈 곳('_g' = 위, 아래, 글자 크기)으로 정한 세로 정렬 {id(칸): 't' 위·'c' 가운데·'b' 아래}.
    빈 곳은 칸 안 여백과 줄 간격(LibreOffice 는 줄 위에 둠)을 품으므로 표 안 가장 작은 위·아래 빈 곳(글이 칸을 채운 칸)을
    빼고 남는 것으로 봄. 남는 곳이 양쪽 다 작은 칸(글이 칸을 채워 알 수 없음)과 쪽에서 잘린 칸('_cut')은 정하지 않음"""
    seen = [c for c in cells if "_g" in c and "_cut" not in c]
    if not seen:
        return {}
    m_top, m_bot = min(c["_g"][0] for c in seen), min(c["_g"][1] for c in seen)
    got = {}
    for c in seen:
        top, bot, size = c["_g"]
        tol = max(2.0, size * 0.5)
        et, eb = top - m_top, bot - m_bot
        if et < tol and eb < tol:
            continue
        if abs(et - eb) <= max(tol, (et + eb) * 0.25):
            got[id(c)] = "c"
        elif et < tol:
            got[id(c)] = "t"
        elif eb < tol:
            got[id(c)] = "b"
    return got


def _most(values, default: str = "t") -> str:
    """반 넘게 나온 값, 없으면 default"""
    n = Counter(values)
    common = n.most_common(1)
    return common[0][0] if common and common[0][1] * 2 > sum(n.values()) else default


def _valign(cells: list[dict], default: str = "t") -> None:
    """'va' ('c' 가운데·'b' 아래, 위는 적지 않음): 정한 칸은 그대로, 못 정한 칸은 표에서 정한 칸들의 대부분,
    표에 정한 칸이 없으면 default(문서 전체의 대부분. 한글 문서는 칸 가운데 정렬이 기본이라 거의 모든 칸이 'c')"""
    got = _va_votes(cells)
    rest = _most(got.values(), default) if got else default
    for c in cells:
        va = got.get(id(c), rest)
        if va in ("c", "b"):
            c["va"] = va


def _encode(t: dict, va: str = "t") -> str:
    """표 → 한 줄. va = 세로 정렬을 정한 칸이 없는 표의 세로 정렬 (_valign)"""
    xs, ys = t["xs"], t["ys"]
    widths = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    heights = [ys[i + 1] - ys[i] for i in range(len(ys) - 1)] if len(ys) - 1 == t["nr"] else None
    _valign(t["cells"], va)
    nr, nc, cells = layout.grid([{k: v for k, v in c.items() if k != "bb" and k[0] != "_"} for c in t["cells"]],
                                t["nr"], t["nc"])
    return layout.encode(nr, nc, cells, widths, heights, head=layout.head_rows(cells, set(range(t.get("hd", 0)))))


def pdf_layout(path: Path) -> str:
    """PDF → 표 모양 글. 표가 없어도 글 줄은 돌려줌: 빈 글이면 store.layout_text 가 부를 때마다 다시 만들어
    (큰 PDF 는 수십 초) 마법사 단계마다 느려짐. 글자가 없는 PDF(스캔 그림)만 빈 글"""
    import pdfplumber
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        reader.decrypt("")
    start = time.monotonic()
    pages = []   # 쪽마다 [(top, 'line'|'table', 값)]
    with pdfplumber.open(str(path)) as pdf:
        for i, page in enumerate(pdf.pages):
            fast = time.monotonic() - start > MAX_SECONDS or _stream_bytes(reader.pages[i]) > HEAVY_PAGE_BYTES
            if fast:
                pages.append((page.height, _fast_lines(reader.pages[i], page.height)))
                continue
            page = _dedupe(page)
            found = find_tables(page)
            H, V = _strokes(page) if found else ([], [])
            raw = [x for t in found for x in _tables(t, H)]
            fills = _fills(page)
            strokes = (H, V, [s[0] for s in H], [s[0] for s in V])
            for t in raw:   # 서식은 안쪽 표로 옮기기 전에 (안쪽 표는 _nest 가 그때 글로 바꿈)
                _style(t, page.chars, fills, [o["bbox"] for o in raw if o is not t and _inside(o["bbox"], t["bbox"])],
                       strokes)
            tables = _nest(raw, page.chars)
            for t in tables:
                t["ph"] = page.height
            # 칸 안 글자만 표 글. 표 테두리 안이어도 칸을 못 찾은 곳(열 선이 없는 아래쪽 등)의 글은 보통 줄로 남김
            cells = [(t["bbox"], [c["bb"] for c in t["cells"]]) for t in tables]

            def outside(obj, cells=cells):
                if obj.get("object_type") != "char":
                    return True
                cx, cy = _center(obj)
                return not any(b[0] - 1 <= cx <= b[2] + 1 and b[1] - 1 <= cy <= b[3] + 1
                               and any(r[0] - 1 <= cx <= r[2] + 1 and r[1] - 1 <= cy <= r[3] + 1 for r in rs)
                               for b, rs in cells)

            items = [(line["top"], "line", _clean(line["text"]), line["bottom"])
                     for line in page.filter(outside).extract_text_lines(return_chars=False)]
            items += [(t["top"], "table", t, t["bottom"]) for t in tables]
            items = [x for x in items if x[1] == "table" or x[2]]
            items.sort(key=lambda x: x[0])
            pages.append((page.height, items))
            page.close()   # 쪽마다 읽은 객체를 버림 (수백 쪽 문서의 메모리)
    # 머리말·꼬리말: 위·아래 띠 안의 줄 중 쪽 번호이거나 글이 똑같이 여러 쪽에 되풀이되는 것.
    # 숫자를 묶어 세지 않음: 서식 쪽 맨 위 '【서식 3】' 같은 진짜 글이 머리말로 빠짐
    seen = Counter()
    for height, items in pages:
        seen.update({x[2] for x in items if x[1] == "line" and _in_band(x, height)})
    repeat = max(3, len(pages) // 4)
    out_items: list = []
    for height, items in pages:
        kept = [x for x in items if not (x[1] == "line" and _in_band(x, height)
                                         and (PAGE_NO.match(x[2]) or seen[x[2]] >= repeat))]
        if kept and kept[0][1] == "table" and out_items and out_items[-1][1] == "table" \
                and _continues(out_items[-1][2], kept[0][2]):
            _join(out_items[-1][2], kept[0][2])
            kept = kept[1:]
        out_items += kept
    va = _most(v for x in out_items if x[1] == "table" for v in _va_votes(x[2]["cells"]).values())
    return "\n".join(_encode(x[2], va) if x[1] == "table" else x[2] for x in out_items)


def _in_band(item, height: float) -> bool:
    return item[0] < height * BAND or item[3] > height * (1 - BAND)


def _stream_bytes(page) -> int:
    """pypdf 쪽의 내용 스트림 크기 (바이트, 쪽이 부르는 폼 XObject 포함·한 단계). 읽지 못하면 0 (보통 쪽으로 봄)"""
    total = 0
    try:
        c = page.get_contents()
        total += len(c.get_data()) if c is not None else 0
        res = page.get("/Resources")
        xo = res.get_object().get("/XObject") if res is not None else None
        for x in (xo.get_object().values() if xo is not None else ()):
            x = x.get_object()
            if x.get("/Subtype") == "/Form":
                total += len(x.get_data())
    except Exception:
        pass
    return total


# pypdf 가 입체 글씨(그림자 여러 겹 + 본 글자)를 뽑은 것: '일반사항일반사항일반사항   일반사항' → '일반사항'
REPEAT = re.compile(r"([가-힣][가-힣 ]{1,29}?)\1{2,}(?:\s*\1(?![가-힣]))?")


def _fast_lines(page, height: float) -> list:
    """pdfplumber 로 읽지 않는 쪽(_모듈 설명 '무거운 쪽'): pypdf 글을 줄로 (표 없음). 위치를 몰라 머리말 띠 검사가 되도록
    첫 줄은 쪽 맨 위, 끝 줄은 쪽 맨 아래로 둠 (쪽 번호 '- 1 -' 이 빠지게)"""
    try:
        text = page.extract_text() or ""
    except Exception:
        text = ""
    lines = [_clean(REPEAT.sub(r"\1", line)) for line in text.split("\n")]
    lines = [line for line in lines if line]
    out = []
    for j, line in enumerate(lines):
        y = 0.0 if j == 0 else (height if j == len(lines) - 1 else height / 2)
        out.append((y, "line", line, y))
    return out
