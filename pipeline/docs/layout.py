"""표 모양을 살린 글 (양식 문서를 Word 로 다시 만들 때 씀).

글은 보통 줄 그대로이고, 표 하나는 한 줄로 '[[표]]' + JSON:
  {"nr": 행 수, "nc": 열 수, "w": [열 너비(pt)…], "h": [행 높이(pt)…], "pd": [왼, 오른, 위, 아래 칸 안 여백(pt)],
   "cells": [{"r": 행, "c": 열, "rs": 행 병합, "cs": 열 병합, "t": 글(줄바꿈 포함)}]}
'w'(열 너비)는 원본 칸 너비에서 구함. 없으면 Word 가 알아서 정함.
'h'(행 높이)는 원본 칸 높이에서 구한 최소 높이. 모르는 행은 0 (Word 가 글에 맞춤). 아는 행이 없으면 키 없음.
표 'pd'(칸 안 여백)는 원본에 있을 때만 (없으면 Word 기본: 좌우 5.4pt, 위아래 0).
표 'hd'(머리글 행 수): 위에서부터 이 수만큼의 행을 쪽이 넘어갈 때마다 다시 보여 줌 (원본이 머리글 행 반복일 때만, 1 이상 nr 미만).
칸 모양(원본에 있을 때만, 없으면 Word 기본: 표 선·검은 글·왼쪽 위 정렬·9pt·기본 자간):
  "bg": 배경 'RRGGBB', "fg": 글자 색 'RRGGBB', "b": 1 = 굵게, "i": 1 = 기울임, "u": 1 = 밑줄, "sz": 글자 크기 pt,
  "ls": 자간 pt(음수 = 좁게), "pd": 이 칸만 다른 안 여백 [왼, 오른, 위, 아래] pt,
  "al": 가로 정렬 "c"(가운데)·"r"(오른쪽), "va": 세로 정렬 "c"(가운데)·"b"(아래),
  "bd": [왼, 위, 오른, 아래] 각 [Word 선 이름(single·dotted·dashed·double…), 굵기 pt, 'RRGGBB'] 또는 null(선 없음)
글자 색·굵기·기울임·밑줄·크기·자간·가로 정렬은 칸에서 글이 있는 첫 문단·첫 글자 기준. 칸 안에서 글자 모양이 부분마다 다르면
  칸 키 "rn" 에 부분마다 따로 (runs: 이어 붙인 글이 't' 와 같을 때만 씀).
표 안의 표는 바깥 칸의 글로도 풀어 넣음: 안쪽 표의 행마다 한 줄, 칸은 " │ " 로 이음 (inner_text). 그 표 모양은 칸 키 "tb" 로 따로 두고
  글과 맞을 때만 Word 에서 칸 안에 표로 그림 (inner_tables).

검색·요구사항 분석에 쓰는 기존 글(Document.text, 표 = '│' 한 줄)과 따로 저장한다 (Document.layout).
"""
import json

PREFIX = "[[표]]"


TEMP_KEYS = ("w", "hh")   # 칸마다 원본 너비·높이 (열 너비·행 높이를 구한 뒤 버림)


def encode(nr: int, nc: int, cells: list[dict], widths: list[float] | None = None,
           heights: list[float] | None = None, pad: list[float] | None = None, head: int = 0) -> str:
    t = {"nr": nr, "nc": nc, "cells": [{k: v for k, v in c.items() if k not in TEMP_KEYS} for c in cells]}
    if widths and len(widths) == nc and all(w > 0 for w in widths):
        t["w"] = [round(w, 1) for w in widths]
    if heights and len(heights) == nr and any(h > 0 for h in heights):
        t["h"] = [round(max(h, 0), 1) for h in heights]
    if pad and len(pad) == 4 and all(0 <= x <= 200 for x in pad):
        t["pd"] = [round(x, 2) for x in pad]
    if isinstance(head, int) and 0 < head < nr:
        t["hd"] = head
    return PREFIX + json.dumps(t, ensure_ascii=False, separators=(",", ":"))


def encode_table(t: dict) -> str:
    """decode 한 표(글만 바꾼 것 등)를 다시 한 줄로"""
    return encode(t["nr"], t["nc"], t["cells"], t.get("w"), t.get("h"), t.get("pd"), t.get("hd") or 0)


def head_rows(cells: list[dict], rows: set[int]) -> int:
    """머리글로 표시된 행(rows) → 위에서부터 이어진 머리글 행 수. 머리글 행에서 시작해 그 아래 행까지 병합된 칸이 있으면
    그 칸 위까지만 (Word 는 머리글 행과 본문 행에 걸친 병합을 머리글로 반복하지 못함)"""
    n = 0
    while n in rows:
        n += 1
    changed = True
    while changed and n:
        changed = False
        for c in cells:
            if c["r"] < n < c["r"] + c.get("rs", 1):
                n, changed = c["r"], True
    return n


def row_heights(cells: list[dict], nr: int) -> list[float] | None:
    """칸 높이('hh', 칸마다) → 행 높이. 병합 안 한 칸 중 가장 높은 값. 모르는 행은 0, 아는 행이 없으면 None"""
    hs = [0.0] * nr
    for c in cells:
        if c.get("rs", 1) == 1 and c.get("hh") and 0 <= c["r"] < nr:
            hs[c["r"]] = max(hs[c["r"]], float(c["hh"]))
    return hs if any(hs) else None


def col_widths(cells: list[dict], nc: int) -> list[float] | None:
    """칸 너비('w', 칸마다) → 열 너비. 병합 안 한 칸의 너비를 먼저 쓰고, 병합 칸은 아는 열을 뺀 나머지를 모르는 열에 나눔.
    끝까지 모르는 열이 있으면 None (Word 가 정하게)"""
    known: dict[int, list[float]] = {}
    for c in cells:
        if c.get("cs", 1) == 1 and c.get("w"):
            known.setdefault(c["c"], []).append(c["w"])
    cols = {k: sorted(v)[len(v) // 2] for k, v in known.items()}   # 같은 열의 칸 너비가 조금씩 다르면 가운데 값
    # 모르는 열이 가장 적은 병합 칸부터 (하나만 모르면 정확히 정해짐). 여러 열을 모르는 칸(행 전체 병합 등)을 먼저 쓰면
    # 똑같이 나눈 값으로 정해 버려, 뒤에서 한 열만 모르는 칸이 있어도 바로잡지 못함
    while len(cols) < nc:
        best = None
        for c in cells:
            span = range(c["c"], c["c"] + c.get("cs", 1))
            unknown = [k for k in span if k not in cols]
            if c.get("w") and unknown and (best is None or len(unknown) < len(best[0])):
                rest = c["w"] - sum(cols[k] for k in span if k in cols)
                if rest > 0:
                    best = (unknown, rest)
        if best is None:
            break
        for k in best[0]:
            cols[k] = best[1] / len(best[0])
    if len(cols) < nc or any(cols[k] <= 0 for k in range(nc)):
        return None
    return [cols[k] for k in range(nc)]


def decode(line: str) -> dict | None:
    if not line.startswith(PREFIX):
        return None
    try:
        t = json.loads(line[len(PREFIX):])
    except ValueError:
        return None
    return t if isinstance(t, dict) and t.get("cells") is not None else None


def flat(line: str) -> str:
    """표 줄 → 기존 형식 '│ 칸 │ 칸 │' (장 제목 찾기·이름 바꾸기 등 글로 다룰 때). 표가 아니면 그대로"""
    t = decode(line)
    if t is None:
        return line
    cells = sorted(t["cells"], key=lambda c: (c.get("r", 0), c.get("c", 0)))
    return "│ " + " │ ".join(" ".join((c.get("t") or "").split()) for c in cells) + " │"


def inner_text(cells: list[dict]) -> str:
    """표 안의 표 → 바깥 칸에 넣을 글. 행마다 한 줄, 칸은 ' │ ' 로 이음. 글 있는 칸이 하나뿐인 행은 그 칸 글 그대로(줄바꿈 유지):
    표지처럼 안쪽 표로 글 자리만 잡은 경우('기 술 제 안 서' / '사업명 :' / '업체명 :')가 원본처럼 줄마다 나옴"""
    rows: dict[int, list[str]] = {}
    for c in sorted(cells, key=lambda c: (c.get("r", 0), c.get("c", 0))):
        t = (c.get("t") or "").strip()
        if t:
            rows.setdefault(c.get("r", 0), []).append(t)
    return "\n".join(ts[0] if len(ts) == 1 else " │ ".join(" ".join(t.split()) for t in ts)
                     for _, ts in sorted(rows.items()))


def grid(cells: list[dict], nr: int = 0, nc: int = 0) -> tuple[int, int, list[dict]]:
    """칸 위치·병합이 표 크기를 넘지 않게 정리 (문서마다 값이 어긋난 경우가 있음). 반환: (행 수, 열 수, 칸)
    문서가 표 크기(nr, nc)를 밝혔으면 그 크기를 믿고 밖의 칸은 버림: HWP 표 캡션('(단위 : 천원)')이 칸처럼 읽히며
    위치가 (54644, 45730) 같은 엉뚱한 값이라, 크기를 칸에 맞춰 늘리면 수십억 칸짜리 표가 되어 Word 만들기가 멈춤.
    크기를 모를 때(0)만 칸에 맞춰 정함"""
    if cells and not (nr > 0 and nc > 0):
        nr = max([nr] + [c["r"] + max(c.get("rs", 1), 1) for c in cells])
        nc = max([nc] + [c["c"] + max(c.get("cs", 1), 1) for c in cells])
    out = []
    for c in cells:
        r, col = c["r"], c["c"]
        if r >= nr or col >= nc:
            continue
        out.append({**c, "rs": max(1, min(c.get("rs", 1), nr - r)), "cs": max(1, min(c.get("cs", 1), nc - col))})
    return nr, nc, out


def map_text(line: str, fn) -> str:
    """표 줄이면 칸마다 fn(글) 을 적용, 아니면 줄 전체에 적용 (자리표시 채우기·옛 이름 바꾸기)"""
    t = decode(line)
    if t is None:
        return fn(line)
    for c in t["cells"]:
        map_cell(c, fn)
    return encode_table(t)


# ---- 칸 안의 표 ('tb') ----
# 칸 키 "tb": [{"at": 줄 번호, "tbl": 표(nr·nc·cells·w…, decode 한 모양)}]. 칸 글 't' 의 at 번째 줄부터가
# inner_text(안쪽 표 칸) 과 같을 때만 Word 에서 그 줄들 대신 칸 안에 표를 그림. 글만 아는 코드가 't' 를 바꿔
# 맞지 않게 되면 안쪽 표는 무시되고 지금처럼 줄 글로 나옴 (그래서 't' 는 늘 검색·이름 바꾸기용 진짜 글)


def inner_tables(c: dict) -> list[dict]:
    """칸의 안쪽 표 중 지금 글('t')과 맞는 것만, 줄 순서대로 (겹치면 앞의 것)"""
    lines = (c.get("t") or "").split("\n")
    out, end = [], 0
    for e in sorted((e for e in c.get("tb") or [] if isinstance(e, dict) and isinstance(e.get("tbl"), dict)
                     and isinstance(e.get("at"), int)), key=lambda e: e["at"]):
        want = inner_text(e["tbl"].get("cells") or []).split("\n")
        if e["at"] >= end and lines[e["at"]:e["at"] + len(want)] == want:
            out.append(e)
            end = e["at"] + len(want)
    return out


def _settle(c: dict) -> None:
    """글과 맞지 않게 된 안쪽 표·부분 모양을 뺌"""
    if "rn" in c and runs(c) is None:
        del c["rn"]
    if "tb" in c:
        ok = inner_tables(c)
        if ok:
            c["tb"] = ok
        else:
            del c["tb"]


# ---- 칸 안 부분 모양 ('rn') ----
# 칸 키 "rn": [{"t": 글, "fg"·"b"·"i"·"u"·"sz"·"ls": 그 부분 모양}] — 칸 안에서 글자 모양이 둘 이상일 때만. 이어 붙이면 칸 글 't' 와
# 같을 때만 씀 (다르면 지금처럼 칸 전체를 첫 글자 모양으로). 'tb' 와 같은 원칙

RUN_KEYS = ("fg", "b", "i", "u", "sz", "ls")


def runs(c: dict) -> list[dict] | None:
    """칸의 부분 모양 (지금 글과 맞을 때만)"""
    rn = c.get("rn")
    if not isinstance(rn, list) or not rn or not all(isinstance(r, dict) for r in rn):
        return None
    return rn if "".join(str(r.get("t") or "") for r in rn) == (c.get("t") or "") else None


def make_runs(pieces: list[tuple[str, dict | None]], text: str) -> list[dict] | None:
    """[(글, 모양 또는 None=공백뿐이라 모양 없음)] → 'rn' 값. 앞뒤 공백을 칸 글처럼 자르고 같은 모양끼리 합침.
    모양이 하나뿐이거나 이어 붙인 글이 text 와 다르면 None"""
    out: list[list] = []
    for t, st in pieces:
        if not t:
            continue
        if out and (st is None or st == out[-1][1]):
            out[-1][0] += t
        elif out and out[-1][1] is None:   # 앞이 공백뿐 → 이 모양으로
            out[-1] = [out[-1][0] + t, st]
        else:
            out.append([t, st])
    if out:
        out[0][0] = out[0][0].lstrip()
        out[-1][0] = out[-1][0].rstrip()
    out = [[t, st or {}] for t, st in out if t]
    if "".join(t for t, _ in out) != text or len({tuple(sorted(st.items())) for _, st in out}) < 2:
        return None
    return [{"t": t, **{k: st[k] for k in RUN_KEYS if k in st}} for t, st in out]


def _splice_runs(rn: list[dict], at: int, n: int, new: str) -> list[dict]:
    """부분 모양 글의 at 부터 n 글자를 new 로. new 는 at 이 들어 있던 부분의 모양"""
    out, pos, put = [], 0, False
    for r in rn:
        t = r.get("t") or ""
        a, b = pos, pos + len(t)
        pos = b
        lo, hi = max(at, a), min(at + n, b)
        if not put and a <= at <= b and (at < b or n == 0 or b == a):
            t = t[:at - a] + new + t[max(hi, at) - a:]
            put = True
        elif lo < hi:
            t = t[:lo - a] + t[hi - a:]
        if t:
            out.append({**r, "t": t})
    return out


def _rebase_runs(rn: list[dict], old: str, new: str) -> list[dict]:
    """글이 old → new 로 바뀐 뒤 부분 모양을 다시 나눔: 같은 글자는 원래 부분에, 바뀐·새 글자는 그 자리가 시작하던 부분에.
    바꿀 낱말이 두 부분에 걸친 경우('한국철도' + '공사' → '{발주기관}')"""
    import difflib

    owner = [i for i, r in enumerate(rn) for _ in str(r.get("t") or "")]   # old 글자마다 부분 번호
    marks: list[int] = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if op == "equal":
            marks += owner[i1:i2]
        elif j2 > j1:
            k = owner[i1] if i1 < len(owner) else (owner[-1] if owner else 0)
            marks += [k] * (j2 - j1)
    out: list[dict] = []
    for ch, k in zip(new, marks):
        if out and out[-1]["_k"] == k:
            out[-1]["t"] += ch
        else:
            out.append({**rn[k], "t": ch, "_k": k})
    return [{x: v for x, v in r.items() if x != "_k"} for r in out]


def map_cell(c: dict, fn) -> None:
    """칸 글에 fn 적용. 안쪽 표 칸·부분 모양에도 같이 적용해 맞으면 남김"""
    rn = runs(c)
    old = c.get("t") or ""
    c["t"] = fn(old)
    if rn is not None:
        c["rn"] = [{**r, "t": fn(r.get("t") or "")} for r in rn]
        if runs(c) is None and len(old) * len(c["t"]) < 4_000_000:   # 부분마다 바꾸면 맞지 않음 → 글 차이로 다시 나눔
            c["rn"] = _rebase_runs(rn, old, c["t"])
    for e in c.get("tb") or []:
        for ic in (e.get("tbl") or {}).get("cells") or []:
            map_cell(ic, fn)
    _settle(c)


def splice_cell(c: dict, at: int, old: str, new: str) -> bool:
    """칸 글의 at 자리 old 를 new 로 (옛 이름 바꾸기). 안쪽 표 줄에 걸리면 안쪽 표 칸에서 같은 old 를 하나씩 바꿔 보아
    글이 맞는 것을 씀 (못 맞추면 그 안쪽 표만 빠지고 줄 글로 나옴). 그 자리 글이 다르면 False"""
    import copy

    text = c.get("t") or ""
    if text[at:at + len(old)] != old:
        return False
    before = [e for e in inner_tables(c)]
    rn = runs(c)
    c["t"] = text[:at] + new + text[at + len(old):]
    if rn is not None:
        c["rn"] = _splice_runs(rn, at, len(old), new)
    fixed = []
    for e in before:
        probe = {"t": c["t"], "tb": [e]}
        if inner_tables(probe):
            fixed.append(e)
            continue
        done = None
        for i, ic in enumerate(e["tbl"].get("cells") or []):
            pos = (ic.get("t") or "").find(old)
            while pos >= 0 and done is None:
                trial = copy.deepcopy(e)
                splice_cell(trial["tbl"]["cells"][i], pos, old, new)
                if inner_tables({"t": c["t"], "tb": [trial]}):
                    done = trial
                pos = (ic.get("t") or "").find(old, pos + 1)
            if done is not None:
                break
        if done is not None:
            fixed.append(done)
    if fixed:
        c["tb"] = fixed
    else:
        c.pop("tb", None)
    _settle(c)
    return True
