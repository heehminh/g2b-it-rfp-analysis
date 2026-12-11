"""
HWP(5.x) / HWPX / PDF 문서에서 본문 텍스트 추출

- HWP: olefile 로 BodyText/Section* 스트림을 읽어 문단 텍스트(PARA_TEXT)만 추출
       표 셀은 '│' 로 구분해서 한 줄로 붙임 (요구사항 표 분석용)
- HWPX: zip 내부 Contents/section*.xml 을 토큰 단위로 읽어 HWP 와 같은 형식으로 추출
- PDF: 페이지별 텍스트 (=== [p.N] === 표시)
- 배포용(암호화) 문서는 추출 불가 -> 안내 문구 반환

명령: python manage.py extract_text <원본폴더 또는 파일> <출력폴더>
"""
import html
import re
import struct
import zipfile
import zlib
from pathlib import Path

import olefile

TAG_BEGIN = 0x10
TAG_PARA_HEADER = TAG_BEGIN + 50
TAG_PARA_TEXT = TAG_BEGIN + 51
TAG_CTRL_HEADER = TAG_BEGIN + 55
TAG_LIST_HEADER = TAG_BEGIN + 56

CHAR_CTRLS = {0, 10, 13, 24, 25, 26, 27, 28, 29, 30, 31}  # 1 wchar 크기


def para_text(buf: bytes) -> str:
    out, i, n = [], 0, len(buf) // 2
    while i < n:
        c = struct.unpack_from("<H", buf, i * 2)[0]
        if c >= 32:
            out.append(chr(c)); i += 1
        elif c in CHAR_CTRLS:
            if c in (10, 13):
                out.append("\n")
            elif c in (30, 31):
                out.append(" ")
            i += 1
        else:  # inline / extended control: 8 wchar
            if c == 9:
                out.append("\t")
            i += 8
    s = "".join(out)
    # 서로게이트 쌍(이모지·특수문자) 결합, 짝 없는 것은 대체문자로
    s = s.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
    return s.rstrip("\n")


def records(data: bytes):
    pos, n = 0, len(data)
    while pos + 4 <= n:
        h = struct.unpack_from("<I", data, pos)[0]; pos += 4
        tag, level, size = h & 0x3FF, (h >> 10) & 0x3FF, (h >> 20) & 0xFFF
        if size == 0xFFF:
            size = struct.unpack_from("<I", data, pos)[0]; pos += 4
        yield tag, level, data[pos:pos + size]
        pos += size


def hwp_to_text(path: Path) -> str:
    ole = olefile.OleFileIO(str(path))
    header = ole.openstream("FileHeader").read()
    props = struct.unpack_from("<I", header, 36)[0]
    compressed, encrypted, distribution = props & 1, props & 2, props & 4
    if encrypted or distribution:
        return f"[추출 불가] 암호/배포용 문서입니다 (props={props:#x})"
    sections = sorted(
        (e for e in ole.listdir() if e[0] == "BodyText"),
        key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
    lines = []
    for entry in sections:
        raw = ole.openstream(entry).read()
        data = zlib.decompress(raw, -15) if compressed else raw
        # 표 셀(LIST_HEADER) 안 문단은 같은 행으로 이어 붙이기 위해 레벨 추적
        cell_level = None
        row = []
        for tag, level, payload in records(data):
            if tag == TAG_LIST_HEADER:
                cell_level = level
                row.append("│")
            elif tag == TAG_PARA_HEADER and cell_level is not None and level <= cell_level - 1:
                # 셀 밖으로 나온 문단 -> 표 행 종료
                if row:
                    lines.append(" ".join(row).strip()); row = []
                cell_level = None
            elif tag == TAG_PARA_TEXT:
                t = para_text(payload).replace("\n", " ").strip()
                if not t:
                    continue
                if cell_level is not None:
                    row.append(t)
                else:
                    lines.append(t)
        if row:
            lines.append(" ".join(row).strip())
    return "\n".join(lines)


HWPX_MAX_UNCOMPRESSED = 300 * 1024 * 1024

HWPX_TOKEN = re.compile(
    r"<hp:tbl\b[^>]*>|</hp:tbl>|<hp:tc\b[^>]*>|</hp:p>|<hp:t\b[^>]*/>|<hp:t\b[^>]*>(.*?)</hp:t>", re.S)


def hwpx_to_text(path: Path) -> str:
    """HWP 추출과 같은 형식: 표 밖 문단은 한 줄씩, 표(최상위)는 셀을 '│'로 이어 한 줄"""
    lines = []
    with zipfile.ZipFile(path) as z:
        # 압축 폭탄 방지: 풀었을 때 전체 크기 상한
        if sum(i.file_size for i in z.infolist()) > HWPX_MAX_UNCOMPRESSED:
            return "[추출 불가] 압축을 푼 크기가 너무 큽니다"
        names = sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n)),
                       key=lambda n: int(re.sub(r"\D", "", n) or 0))
        for n in names:
            xml = z.read(n).decode("utf-8", "replace")
            depth, para, row = 0, [], []
            for m in HWPX_TOKEN.finditer(xml):
                tok = m.group(0)
                if tok.startswith("<hp:tbl"):
                    if para and depth == 0:  # 표를 품은 문단의 앞부분 텍스트
                        lines.append(" ".join(para).strip()); para = []
                    depth += 1
                elif tok == "</hp:tbl>":
                    depth = max(depth - 1, 0)
                    if depth == 0 and row:
                        lines.append(" ".join(row).strip()); row = []
                elif tok.startswith("<hp:tc"):
                    if para:
                        row.append(" ".join(para)); para = []
                    row.append("│")
                elif tok == "</hp:p>":
                    t = " ".join(para).strip(); para = []
                    if not t:
                        continue
                    (row if depth > 0 else lines).append(t)
                elif m.group(1) is not None:
                    t = html.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
                    t = re.sub(r"\s+", " ", t).strip()
                    if t:
                        para.append(t)
            if row:
                lines.append(" ".join(row).strip())
    return "\n".join(l for l in lines if l.strip("│ "))


def pdf_to_text(path: Path) -> str:
    """PDF: 페이지별 텍스트 (표 구조는 유지되지 않음). pypdf 필요"""
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:
            return "[추출 불가] 암호화된 PDF입니다"
    pages = []
    for i, page in enumerate(reader.pages, 1):
        t = page.extract_text() or ""
        pages.append(f"\n=== [p.{i}] ===\n{t.strip()}")
    return "\n".join(pages).strip()


def head_text(path: Path, lines: int = 400, pages: int = 5) -> str | None:
    """문서 앞부분 글 (사업명 찾기 등 rfpdoc.old_title 용). PDF 는 lines 줄 또는 pages 쪽까지만 읽음:
    그림이 무거운 PDF 는 pypdf 도 쪽당 1초쯤 걸려 전체를 읽으면 수십 초. HWP·HWPX 는 전체(빠름)"""
    if path.suffix.lower() != ".pdf":
        return extract_file(path)
    from pypdf import PdfReader
    reader = PdfReader(str(path))
    if reader.is_encrypted:
        reader.decrypt("")
    out: list[str] = []
    for page in reader.pages[:pages]:
        out += (page.extract_text() or "").splitlines()
        if len(out) >= lines:
            break
    return "\n".join(out)


SUPPORTED = {".hwp", ".hwpx", ".pdf"}


def extract_file(path: Path) -> str | None:
    """지원 형식이면 텍스트, 아니면 None"""
    ext = path.suffix.lower()
    if ext in (".hwp", ".hwpx"):
        # 확장자가 실제 형식과 다른 파일이 있어(.hwpx인데 구형 HWP 등) 앞부분 내용으로 판별
        with open(path, "rb") as f:
            magic = f.read(4)
        if magic[:2] == b"PK":                       # zip -> HWPX
            return hwpx_to_text(path)
        if magic == bytes([0xD0, 0xCF, 0x11, 0xE0]):  # OLE -> 구형 HWP
            return hwp_to_text(path)
        return hwp_to_text(path) if ext == ".hwp" else hwpx_to_text(path)
    if ext == ".pdf":
        return pdf_to_text(path)
    return None


# ---------------------------------------------------------------- 표 모양을 살린 글 (docs/layout.py 형식)

TAG_TABLE = TAG_BEGIN + 61
TAG_BORDER_FILL = TAG_BEGIN + 4    # DocInfo: 칸 테두리·배경
TAG_CHAR_SHAPE = TAG_BEGIN + 5     # DocInfo: 글자 모양 (색·굵기·크기)
TAG_PARA_SHAPE = TAG_BEGIN + 9     # DocInfo: 문단 모양 (정렬)
TAG_PARA_CHAR_SHAPE = TAG_BEGIN + 52

# 선 종류 → Word 선 이름 (HWP 숫자 / HWPX 이름). None = 선 없음
HWP_STROKES = {0: None, 1: "single", 2: "dashed", 3: "dotted", 4: "dotDash", 5: "dotDotDash", 6: "dashed",
               7: "dotted", 8: "double", 9: "double", 10: "double", 11: "triple", 12: "wave", 13: "doubleWave"}
HWPX_STROKES = {"NONE": None, "SOLID": "single", "DASH": "dashed", "DOT": "dotted", "DASH_DOT": "dotDash",
                "DASH_DOT_DOT": "dotDotDash", "LONG_DASH": "dashed", "CIRCLE": "dotted", "DOUBLE_SLIM": "double",
                "SLIM_THICK": "double", "THICK_SLIM": "double", "SLIM_THICK_SLIM": "triple", "WAVE": "wave",
                "DOUBLE_WAVE": "doubleWave"}
HWP_WIDTH_MM = [0.1, 0.12, 0.15, 0.2, 0.25, 0.3, 0.4, 0.5, 0.6, 0.7, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0]
THIN = ["single", 0.5, "000000"]   # 보통 표 선 → 따로 적지 않음 (Word 기본 선)
# 정렬 → layout 'al'·'va'. 왼쪽·양쪽·배분 정렬과 위 정렬은 Word 기본(왼쪽 위)이라 적지 않음
HWP_ALIGN = {2: "r", 3: "c"}            # 문단 모양 속성 bit 2~4: 0 양쪽, 1 왼쪽, 2 오른쪽, 3 가운데, 4 배분, 5 나눔
HWP_VALIGN = {1: "c", 2: "b"}           # 칸 리스트 헤더 속성 bit 21~22: 0 위, 1 가운데, 2 아래
HWPX_ALIGN = {"CENTER": "c", "RIGHT": "r"}
HWPX_VALIGN = {"CENTER": "c", "BOTTOM": "b"}


def _size(hwpunit: int, spacing_pct: int = 0) -> dict:
    """글자 크기(1/100 pt)·자간(글자 크기의 %) → layout 'sz'·'ls'. 이상한 값은 빼고"""
    if not 100 <= hwpunit <= 20000:
        return {}
    out = {"sz": hwpunit / 100}
    if spacing_pct and -50 <= spacing_pct <= 50:
        out["ls"] = round(hwpunit / 100 * spacing_pct / 100, 2)
    return out


def _pad(left, right, top, bottom) -> list[float]:
    """칸 안 여백 HWPUNIT → pt [왼, 오른, 위, 아래]"""
    return [v / 100 for v in (left, right, top, bottom)]


def _look(sides: list, bg: str | None) -> dict:
    """칸 선 [왼, 위, 오른, 아래] (각 (Word 선 이름|None, 굵기 mm, 'RRGGBB')) 와 배경 → layout 칸 키 bd·bg.
    가는 선(0.4mm 미만)은 Word 기본 굵기 0.5pt 로"""
    out = {}
    bd = []
    for kind, mm, color in sides:
        if not kind:
            bd.append(None)
            continue
        pt = mm * 72 / 25.4
        bd.append([kind, 0.5 if pt < 1.1 else round(pt, 2), color])
    if any(b != THIN for b in bd):
        out["bd"] = bd
    if bg and bg != "FFFFFF":
        out["bg"] = bg
    return out


def _bgr(v: int) -> str:
    """HWP COLORREF(0x00BBGGRR) → 'RRGGBB'"""
    return "%02X%02X%02X" % (v & 0xFF, (v >> 8) & 0xFF, (v >> 16) & 0xFF)


def _hwp_styles(ole, compressed) -> tuple[list[dict], list[dict], list[dict]]:
    """DocInfo → (칸 모양 목록[id-1], 글자 모양 목록[id], 문단 모양 목록[id]). 읽지 못하면 빈 목록 (선·색 없이 표만)"""
    fills, chars, paras = [], [], []
    try:
        raw = ole.openstream("DocInfo").read()
        data = zlib.decompress(raw, -15) if compressed else raw
        for tag, _level, p in records(data):
            if tag == TAG_BORDER_FILL and len(p) >= 36:
                sides = []
                for k in (0, 2, 1, 3):   # 저장 순서 왼·오른·위·아래 → 왼·위·오른·아래
                    kind, width, color = struct.unpack_from("<BBI", p, 2 + 6 * k)
                    sides.append((HWP_STROKES.get(kind, "single"), HWP_WIDTH_MM[width & 15], _bgr(color)))
                fill = struct.unpack_from("<I", p, 32)[0]
                bg = None
                if fill & 1 and len(p) >= 40:
                    v = struct.unpack_from("<I", p, 36)[0]
                    bg = None if v >> 24 else _bgr(v)   # 0xFFFFFFFF = 색 없음
                fills.append(_look(sides, bg))
            elif tag == TAG_CHAR_SHAPE and len(p) >= 56:
                size, attr = struct.unpack_from("<iI", p, 42)
                color = _bgr(struct.unpack_from("<I", p, 52)[0])
                spacing = struct.unpack_from("<b", p, 21)[0]   # 언어별 자간 7개 중 한글
                # 속성 bit 0 기울임, bit 1 진하게, bit 2~3 밑줄 종류(1 = 글자 아래). 기울임·밑줄은 문서 형식 설명대로 넣음
                # (HWP 원본이 디스크에 없어 실제 파일로는 확인 못 함)
                chars.append({**({"fg": color} if color != "000000" else {}), **({"b": 1} if attr & 2 else {}),
                              **({"i": 1} if attr & 1 else {}), **({"u": 1} if (attr >> 2) & 3 == 1 else {}),
                              **_size(size, spacing)})
            elif tag == TAG_PARA_SHAPE and len(p) >= 4:
                al = HWP_ALIGN.get((struct.unpack_from("<I", p, 0)[0] >> 2) & 7)
                paras.append({"al": al} if al else {})
    except (OSError, zlib.error, struct.error):
        return [], [], []
    return fills, chars, paras
TBL_ID = b" lbt"   # 컨트롤 ID 'tbl ' (리틀 엔디언)


def _cell_text(parts: list[str]) -> str:
    return "\n".join(p for p in parts if p.strip()).strip()


def hwp_layout(path: Path) -> str:
    """HWP → 글 + 표([[표]] 줄). 표 레코드 아래 칸(LIST_HEADER)의 열·행 위치와 병합 수를 읽음"""
    from . import layout

    ole = olefile.OleFileIO(str(path))
    header = ole.openstream("FileHeader").read()
    props = struct.unpack_from("<I", header, 36)[0]
    if props & 6:
        return ""
    compressed = props & 1
    sections = sorted((e for e in ole.listdir() if e[0] == "BodyText"),
                      key=lambda e: int(re.sub(r"\D", "", e[1]) or 0))
    fills, chars, paras = _hwp_styles(ole, compressed)
    lines = []
    for entry in sections:
        raw = ole.openstream(entry).read()
        data = zlib.decompress(raw, -15) if compressed else raw
        stack = []   # 열린 표: {"lvl", "nr", "nc", "cells", "cur"}

        def close():
            t = stack.pop()
            for c in t["cells"]:
                c["t"] = _cell_text(c.pop("parts"))
                for k in ("_text", "_char", "_para"):
                    c.pop(k, None)
            if stack and stack[-1]["cur"] is not None:   # 표 안의 표 → 바깥 칸의 글로
                stack[-1]["cur"]["parts"].append(layout.inner_text(t["cells"]))
            elif t["cells"]:
                nr, nc, cells = layout.grid(t["cells"], t["nr"], t["nc"])
                lines.append(layout.encode(nr, nc, cells, layout.col_widths(cells, nc), layout.row_heights(cells, nr),
                                           t.get("pd")))

        for tag, level, payload in records(data):
            while stack and level <= stack[-1]["lvl"]:
                close()
            if tag == TAG_CTRL_HEADER and payload[:4] == TBL_ID:
                stack.append({"lvl": level, "nr": 0, "nc": 0, "cells": [], "cur": None})
            elif stack and level == stack[-1]["lvl"] + 1 and tag == TAG_TABLE and len(payload) >= 8:
                stack[-1]["nr"], stack[-1]["nc"] = struct.unpack_from("<HH", payload, 4)
                if len(payload) >= 18:   # 표 안쪽 여백 (칸 기본 여백) 왼·오른·위·아래
                    stack[-1]["pd"] = _pad(*struct.unpack_from("<HHHH", payload, 10))
            elif stack and level == stack[-1]["lvl"] + 1 and tag == TAG_LIST_HEADER and len(payload) >= 20:
                col, row, cs, rs, width, height = struct.unpack_from("<HHHHII", payload, 8)
                # 칸 너비·높이: HWPUNIT(1/7200 인치) → pt
                cell = {"r": row, "c": col, "rs": rs or 1, "cs": cs or 1, "w": width / 100, "hh": height / 100,
                        "parts": []}
                va = HWP_VALIGN.get((struct.unpack_from("<I", payload, 2)[0] >> 21) & 3)
                if va:
                    cell["va"] = va
                if len(payload) >= 34:   # 칸 모양 번호 (1부터)
                    bf = struct.unpack_from("<H", payload, 32)[0]
                    if 0 < bf <= len(fills):
                        cell.update(fills[bf - 1])
                stack[-1]["cells"].append(cell)
                stack[-1]["cur"] = cell
            elif (tag == TAG_PARA_CHAR_SHAPE and stack and stack[-1]["cur"] is not None
                  and stack[-1]["cur"].pop("_text", False) and len(payload) >= 8):
                # 칸에서 글이 있는 첫 문단의 첫 글자 모양 = 칸 글자 색·굵기·크기, 그 문단 모양 = 칸 가로 정렬
                cur = stack[-1]["cur"]
                cs_id = struct.unpack_from("<I", payload, 4)[0]
                if "_char" not in cur:
                    if cs_id < len(chars):
                        cur.update(chars[cs_id])
                    if cur.get("_para") is not None and cur["_para"] < len(paras):
                        cur.update(paras[cur["_para"]])
                cur["_char"] = 1
            elif tag == TAG_PARA_HEADER and stack and stack[-1]["cur"] is not None and len(payload) >= 10:
                stack[-1]["cur"]["_para"] = struct.unpack_from("<H", payload, 8)[0]
            elif tag == TAG_PARA_TEXT:
                t = para_text(payload).replace("\n", " ").strip()
                if stack and stack[-1]["cur"] is not None:
                    stack[-1]["cur"]["parts"].append(t)
                    stack[-1]["cur"]["_text"] = bool(t)
                elif t:
                    lines.append(t)
        while stack:
            close()
    return "\n".join(lines)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def hwpx_layout(path: Path) -> str:
    """HWPX → 글 + 표([[표]] 줄). hp:tc 의 cellAddr(열·행)·cellSpan(병합)을 읽음"""
    import xml.etree.ElementTree as ET

    from . import layout

    def text_of(el, skip_tables=True) -> str:
        """문단 글. 표는 건너뜀(따로 처리), 글상자 등 다른 개체의 글은 이어 붙임"""
        out = []
        for ch in el:
            name = _local(ch.tag)
            if name == "tbl" and skip_tables:
                continue
            if name == "t":
                out.append("".join(ch.itertext()))
            else:
                out.append(text_of(ch, skip_tables))
        return "".join(out)

    OUTSIDE = {"x": 1}   # 글자(run) 밖의 글 → 그 칸은 부분 모양을 쓰지 않음

    def split_at_tables(p) -> list:
        """문단 → [글 조각, 표, 글 조각, …]. 글 조각 = [(글, 글자 모양 또는 None=공백뿐)]. 표 안으로는 내려가지 않음.
        화면에 놓이는 차례를 따름 (실제 HWPX 의 lineseg 위치로 확인):
        - 글자처럼 취급하는 표(pos@treatAsChar=1)는 글 속 그 자리 → 표 뒤 글은 표 다음 줄 ('* 대기업인 … 하한' 이 표 아래)
        - 떠 있는 표는 문단 기준 위치(보통 첫 줄 아래)에 놓여 문단 글이 먼저 → 문단 글을 다 쓰고 표
          ('2) 기술제안서(비계량부문Ⅱ)' 문단에 붙은 표가 그 제목 아래)
        - 글 없는 글자처럼 취급하는 표(예: '겉표지 오른쪽 위에 [빈 상자] (가로5cm×세로2.5cm) 표기')는 글 줄 안의 작은 상자
          → 줄을 나누지 않고 떠 있는 표처럼 뒤에 (전과 같음)"""
        out, floating = [[]], []

        def walk(el, st):
            for ch in el:
                name = _local(ch.tag)
                if name == "tbl":
                    pos = next((x for x in ch if _local(x.tag) == "pos"), None)
                    if pos is not None and pos.get("treatAsChar") == "1" and text_of(ch, skip_tables=False).strip():
                        out.extend([ch, []])
                    else:
                        floating.append(ch)
                elif name == "t":
                    t = "".join(ch.itertext())
                    out[-1].append((t, st if t.strip() else None))
                elif name == "run" and st is OUTSIDE:   # 글상자 안 글자는 바깥 글자 모양 (전과 같음)
                    walk(ch, {k: v for k, v in chars.get(ch.get("charPrIDRef"), {}).items() if k in layout.RUN_KEYS})
                else:
                    walk(ch, st)

        walk(p, OUTSIDE)
        for tbl in floating:
            out.extend([tbl, []])
        return out

    def cell_runs(parts, pieces):
        """칸의 문단 조각 → 'rn' (칸 글 _cell_text 와 같은 방식으로 이음). 모양이 하나뿐이면 None"""
        seq = []
        for part, ps in zip(parts, pieces):
            if not part.strip():
                continue
            if seq:
                seq.append(("\n", None))
            seq += ps
        if any(st is OUTSIDE for _, st in seq):
            return None
        return layout.make_runs(seq, _cell_text(parts))

    def margin(el) -> list[float]:
        return _pad(*(int(el.get(k, 0) or 0) for k in ("left", "right", "top", "bottom")))

    def table(tbl) -> tuple:
        cells, heads = [], set()
        for tr in (x for x in tbl if _local(x.tag) == "tr"):
            for tc in (x for x in tr if _local(x.tag) == "tc"):
                addr = next((x for x in tc if _local(x.tag) == "cellAddr"), None)
                span = next((x for x in tc if _local(x.tag) == "cellSpan"), None)
                size = next((x for x in tc if _local(x.tag) == "cellSz"), None)
                if addr is None:
                    continue
                # 칸의 문단만 차례로 (안쪽 표의 문단은 빼고, 안쪽 표는 그 문단 뒤에 행마다 한 줄로 = layout.inner_text).
                # tc.iter() 로 모으면 안쪽 표의 글이 문단으로 한 번, 안쪽 표로 한 번 더 들어감
                parts, first, run, inners = [], None, None, []
                pieces = []   # 문단마다 [(글, 모양)] (부분 모양 'rn' 용)
                for p in _own(tc, "p"):
                    if first is None and text_of(p).strip():
                        first = p   # 글이 있는 첫 문단 = 칸 가로 정렬
                        run = next((r for r in _own(p, "run")
                                    if any((t.text or "").strip() for t in r if _local(t.tag) == "t")), None)
                    for k, seg in enumerate(split_at_tables(p)):
                        if k % 2:   # 안쪽 표: 놓인 자리에 (문단 안에서 표 뒤 글은 표 다음 줄로)
                            sub_t = layout.decode(layout.encode(*table(seg)))   # 칸 키 'tb' 로 남길 표 모양
                            inners.append((len(parts), sub_t))
                            parts.append(layout.inner_text(sub_t["cells"]))
                            pieces.append([(parts[-1], None)])   # 안쪽 표 줄: Word 에서 표로 그리므로 모양 없음(앞뒤에 붙임)
                        else:
                            parts.append("".join(t for t, _ in seg))
                            pieces.append(seg)
                # 안쪽 표가 칸 글의 몇 번째 줄부터인지 (_cell_text 는 빈 문단을 뺌)
                tb = [{"at": sum(len(parts[j].split("\n")) for j in range(i) if parts[j].strip()), "tbl": sub_t}
                      for i, sub_t in inners if parts[i].strip()]
                sub = next((x for x in tc if _local(x.tag) == "subList"), None)
                own = next((x for x in tc if _local(x.tag) == "cellMargin"), None) if tc.get("hasMargin") == "1" else None
                va = HWPX_VALIGN.get(sub.get("vertAlign")) if sub is not None else None
                if tc.get("header") == "1":   # 머리글 칸 (표가 '머리글 행 반복'일 때 쪽마다 다시 나옴)
                    heads.update(range(int(addr.get("rowAddr", 0)),
                                       int(addr.get("rowAddr", 0)) + (int(span.get("rowSpan", 1)) if span is not None else 1)))
                cells.append({"r": int(addr.get("rowAddr", 0)), "c": int(addr.get("colAddr", 0)),
                              "rs": int(span.get("rowSpan", 1)) if span is not None else 1,
                              "cs": int(span.get("colSpan", 1)) if span is not None else 1,
                              "w": int(size.get("width", 0) or 0) / 100 if size is not None else 0,   # HWPUNIT → pt
                              "hh": int(size.get("height", 0) or 0) / 100 if size is not None else 0,
                              "t": _cell_text(parts),
                              **fills.get(tc.get("borderFillIDRef"), {}),
                              **(chars.get(run.get("charPrIDRef"), {}) if run is not None else {}),
                              **(paras.get(first.get("paraPrIDRef"), {}) if first is not None else {}),
                              **({"va": va} if va else {}),
                              **({"pd": margin(own)} if own is not None else {}),
                              **({"tb": tb} if tb else {}),
                              **({"rn": rn} if (rn := cell_runs(parts, pieces)) else {})})
        nr, nc, cells = layout.grid(cells, int(tbl.get("rowCnt", 0) or 0), int(tbl.get("colCnt", 0) or 0))
        inm = next((x for x in tbl if _local(x.tag) == "inMargin"), None)
        return (nr, nc, cells, layout.col_widths(cells, nc), layout.row_heights(cells, nr),
                margin(inm) if inm is not None else None,
                layout.head_rows(cells, heads) if tbl.get("repeatHeader") == "1" else 0)

    lines = []
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > HWPX_MAX_UNCOMPRESSED:
            return ""
        fills, chars, paras = _hwpx_styles(z)
        names = sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml", n)),
                       key=lambda n: int(re.sub(r"\D", "", n) or 0))
        for n in names:
            root = ET.fromstring(z.read(n))
            for p in (x for x in root if _local(x.tag) == "p"):   # 본문 문단 (표 칸 안 문단은 table() 이 읽음)
                for k, seg in enumerate(split_at_tables(p)):   # 표 안의 표는 바깥 표가 처리 (split 이 표 안으로 안 들어감)
                    if not k % 2:
                        if t := " ".join("".join(x for x, _ in seg).split()):
                            lines.append(t)
                        continue
                    tbl = seg
                    # 표 캡션('< 추 진 일 정 >')은 표 밖 글 한 줄로: 위쪽 캡션은 표 앞, 나머지는 표 뒤
                    cap = next((x for x in tbl if _local(x.tag) == "caption"), None)
                    words = [w for w in (" ".join(text_of(x).split()) for x in _own(cap, "p")) if w] if cap is not None else []
                    top = cap is not None and cap.get("side", "BOTTOM") == "TOP"
                    lines += (words if top else []) + [layout.encode(*table(tbl))] + ([] if top else words)
    return "\n".join(lines)


def _own(el, name: str):
    """el 아래의 name 요소 (문서 순서). 찾은 요소 안과 표(tbl) 안으로는 내려가지 않음 → 안쪽 표의 문단·글자는 빠짐"""
    for ch in el:
        tag = _local(ch.tag)
        if tag == name:
            yield ch
        elif tag != "tbl":
            yield from _own(ch, name)


def _hwpx_color(v: str | None) -> str | None:
    v = (v or "").lstrip("#").upper()
    return v if re.fullmatch(r"[0-9A-F]{6}", v) else None   # 'none' 등 = 색 없음


def _hwpx_styles(z) -> tuple[dict, dict, dict]:
    """Contents/header.xml → ({borderFill id: 칸 키}, {charPr id: 글자 키}, {paraPr id: 정렬 키}).
    없거나 읽지 못하면 빈 사전"""
    import xml.etree.ElementTree as ET

    fills, chars, paras = {}, {}, {}
    try:
        root = ET.fromstring(z.read("Contents/header.xml"))
    except (KeyError, ET.ParseError):
        return fills, chars, paras
    for el in root.iter():
        name = _local(el.tag)
        if name == "borderFill":
            kids = {_local(x.tag): x for x in el}
            sides = []
            for side in ("leftBorder", "topBorder", "rightBorder", "bottomBorder"):
                b = kids.get(side)
                if b is None:
                    sides.append(("single", 0.12, "000000"))
                    continue
                m = re.match(r"\s*([\d.]+)", b.get("width") or "")
                sides.append((HWPX_STROKES.get(b.get("type", "SOLID"), "single"), float(m.group(1)) if m else 0.12,
                              _hwpx_color(b.get("color")) or "000000"))
            brush = next((x for x in el.iter() if _local(x.tag) == "winBrush"), None)
            fills[el.get("id")] = _look(sides, _hwpx_color(brush.get("faceColor")) if brush is not None else None)
        elif name == "charPr":
            color = _hwpx_color(el.get("textColor"))
            bold = any(_local(x.tag) == "bold" for x in el)
            height = el.get("height") or ""
            sp = next((x for x in el if _local(x.tag) == "spacing"), None)
            pct = sp.get("hangul", "0") if sp is not None else "0"
            italic = any(_local(x.tag) == "italic" for x in el)
            ul = next((x for x in el if _local(x.tag) == "underline"), None)
            under = ul is not None and ul.get("type") == "BOTTOM"   # NONE = 없음, TOP(윗줄)은 Word 에 없어 뺌
            chars[el.get("id")] = {**({"fg": color} if color and color != "000000" else {}), **({"b": 1} if bold else {}),
                                   **({"i": 1} if italic else {}), **({"u": 1} if under else {}),
                                   **(_size(int(height), int(pct) if re.fullmatch(r"-?\d+", pct) else 0)
                                      if height.isdigit() else {})}
        elif name == "paraPr":
            align = next((x for x in el.iter() if _local(x.tag) == "align"), None)
            al = HWPX_ALIGN.get(align.get("horizontal")) if align is not None else None
            paras[el.get("id")] = {"al": al} if al else {}
    return fills, chars, paras


def _ancestors(root, target) -> list:
    """root 안에서 target 의 조상들 (target 제외, root 제외)"""
    path = []

    def walk(el):
        for ch in el:
            if ch is target:
                return True
            path.append(ch)
            if walk(ch):
                return True
            path.pop()
        return False

    walk(root)
    return path


def layout_file(path: Path) -> str:
    """표 모양을 살린 글. HWP·HWPX·PDF (PDF 는 선으로 표를 찾음 → pdf_layout)"""
    ext = path.suffix.lower()
    if ext not in (".hwp", ".hwpx", ".pdf"):
        return ""
    with open(path, "rb") as f:
        magic = f.read(4)
    if magic == b"%PDF":
        from .pdf_layout import pdf_layout
        return pdf_layout(path)
    if magic[:2] == b"PK":
        return hwpx_layout(path)
    if magic == bytes([0xD0, 0xCF, 0x11, 0xE0]):
        return hwp_layout(path)
    return ""
