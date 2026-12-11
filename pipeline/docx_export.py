"""초안 → Word(.docx). 요구사항 표는 초안 화면(제안요청서 요구사항 표 양식)과 같은 모양.

한글 글꼴: python-docx 의 font.name 은 영문 글꼴만 바꾸므로 w:eastAsia 도 따로 지정해야 한글이 대체 글꼴로 나오지 않음.
"""
import io
from pathlib import Path

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.simpletypes import ST_Merge
from docx.shared import Cm, Length, Pt, RGBColor

FONT = "맑은 고딕"
LABEL_FILL = "F2F2F2"
PAGE_WIDTH_PT = 481.9   # A4 너비 21cm - 좌우 여백 2cm×2 = 17cm

META_LABELS = [("org", "발주기관"), ("period", "사업기간"), ("budget", "사업예산"),
               ("manager_dept", "담당 부서"), ("manager_name", "담당자"), ("manager_contact", "연락처")]


FONT_ATTRS = tuple(qn(a) for a in ("w:ascii", "w:hAnsi", "w:eastAsia"))


def _font(run_or_style, size=None, bold=None):
    # 글꼴 이름은 w:rFonts 에 바로 씀 (python-docx 의 font.name 은 같은 일을 더 느리게 함. 글자 수천 개라 차이가 큼)
    rpr = run_or_style._element.get_or_add_rPr()
    fonts = rpr.get_or_add_rFonts()   # rPr 안 순서에 맞는 자리 (맨 앞)
    for attr in FONT_ATTRS:
        fonts.set(attr, FONT)
    if size:
        rpr.sz_val = Pt(size)
    if bold is not None:
        rpr._set_bool_val("b", bold)


def _shade(cell, fill=LABEL_FILL):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def _write(cell, text, bold=False, label=False):
    cell.text = ""
    lines = (text or "").split("\n")
    p = cell.paragraphs[0]
    for i, line in enumerate(lines):
        if i:
            p = cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        _font(p.add_run(line), size=10, bold=bold or label)
    if label:
        _shade(cell)


# python-docx 1.2.0 의 default.docx 사본. 보안 프로그램이 .docx 를 지우므로 확장자를 바꿔 저장소에 둠
BLANK_BACKUP = Path(__file__).parent / "rfp_template" / "default_docx.bak"


def _blank_template() -> str | None:
    """python-docx 빈 문서 서식 경로 (None 이면 python-docx 기본). 보안 프로그램이 site-packages 의 default.docx 까지
    지우는 일이 있어(2026-12-10), 없으면 백업(BLANK_BACKUP)으로 되살려 씀. 되살릴 수 없으면(쓰기 권한 등) 백업을 바로 쓰고
    (python-docx 는 확장자가 아니라 zip 인지로 판단), 백업도 없으면 같은 내용을 풀어 둔 default-docx-template 폴더"""
    import shutil

    import docx
    base = Path(docx.__file__).parent / "templates"
    target = base / "default.docx"
    if target.exists():
        return None
    if BLANK_BACKUP.exists():
        try:
            shutil.copyfile(BLANK_BACKUP, target)
            return None
        except OSError:
            return str(BLANK_BACKUP)
    folder = base / "default-docx-template"
    return str(folder) if folder.is_dir() else None


def new_document() -> Document:
    doc = Document(_blank_template())
    for name in ("Normal", "Heading 1", "Heading 2", "Title"):
        _font(doc.styles[name])
    doc.styles["Normal"].font.size = Pt(10)
    for s in doc.sections:
        s.left_margin = s.right_margin = Cm(2)
        s.top_margin = s.bottom_margin = Cm(2)
    return doc


def heading(doc, text, level=1):
    h = doc.add_heading(level=level)
    r = h.add_run(text)
    _font(r, bold=True)
    r.font.color.rgb = RGBColor(0, 0, 0)
    return h


def meta_table(doc, meta: dict):
    rows = [(label, meta.get(k)) for k, label in META_LABELS if meta.get(k)]
    if not rows:
        return
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for label, value in rows:
        c = t.add_row().cells
        _write(c[0], label, label=True)
        _write(c[1], value)
        c[0].width, c[1].width = Cm(4), Cm(13)
    doc.add_paragraph()


CHECK_FILL = "FFF1A8"   # 확인 전 자동 작성 세부내용 (초안 화면 노란 칸과 같은 색)
CHECK_NOTE = ("[확인 필요] 노란색 세부내용은 표준 요구사항 사전·다른 기관 제안요청서·AI 로 자동으로 채운 뒤 "
              "아직 사람이 확인하지 않은 내용입니다. 확인하고 초안 화면에서 '확인함'을 누르면 표시가 없어집니다.")


def requirement_table(doc, it, display_id: str, name_label: str):
    """초안 화면의 요구사항 표: 분류 / 고유번호 / 명칭 / 상세설명(정의·세부 내용) / 산출정보.
    확인 전 자동 작성 세부내용(it.needs_check)은 칸을 노란색으로 칠하고 글자에도 형광펜 (PDF 로 바꿔도 남음)"""
    t = doc.add_table(rows=6, cols=3)
    t.style = "Table Grid"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = (Cm(3.2), Cm(2.3), Cm(11.5))
    for row in t.rows:
        for c, w in zip(row.cells, widths):
            c.width = w
    simple = [(0, "요구사항 분류", it.get_category_display()), (1, "요구사항 고유번호", display_id),
              (2, name_label, it.name), (5, "산출정보", it.output)]
    for r, label, value in simple:
        a, b, c = t.rows[r].cells
        a.merge(b)
        _write(t.rows[r].cells[0], label, label=True)
        _write(c, value)
    head = t.cell(3, 0).merge(t.cell(4, 0))
    _write(head, "요구사항 상세설명", label=True)
    _write(t.cell(3, 1), "정의", label=True)
    _write(t.cell(3, 2), it.definition)
    _write(t.cell(4, 1), "세부 내용", label=True)
    _write(t.cell(4, 2), it.detail or it.suggested_detail)
    if getattr(it, "needs_check", False):
        cell = t.cell(4, 2)
        _shade(cell, CHECK_FILL)
        for p in cell.paragraphs:
            for r in p.runs:
                r.font.highlight_color = WD_COLOR_INDEX.YELLOW
    doc.add_paragraph()


def requirements_docx(draft, items, profile) -> bytes:
    doc = new_document()
    title = doc.add_paragraph()
    _font(title.add_run(f"요구사항 정의서 — {draft.title}"), size=16, bold=True)
    meta_table(doc, draft.meta or {})
    if any(getattr(it, "needs_check", False) for it in items):
        _para(doc, CHECK_NOTE, color=GUIDE_COLOR, italic=True)
    last = None
    for it in items:
        if it.category != last:
            heading(doc, f"{it.get_category_display()} ({it.category})", level=2)
            last = it.category
        requirement_table(doc, it, profile.req_id(it.category, it.seq), profile.name_label)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- 제안요청서 전체 (표지 · 목차 · 장)

GUIDE_COLOR = RGBColor(0x9A, 0x67, 0x00)
MAX_TABLE_CELLS = 20000   # 실제 양식 표는 많아야 수백 칸


def _para(doc, text, size=10, bold=False, color=None, align=None, italic=False):
    p = doc.add_paragraph()
    r = p.add_run(text)
    _font(r, size=size, bold=bold)
    r.italic = italic
    if color:
        r.font.color.rgb = color
    if align is not None:
        p.alignment = align
    p.paragraph_format.space_after = Pt(2)
    return p


def _guide(doc, text):
    """사람이 채워야 할 자리: '[작성 필요]' + 작성방법 (색으로 구분)"""
    _para(doc, f"[작성 필요] {text}", color=GUIDE_COLOR, italic=True)


BORDER_SIDES = ("left", "top", "right", "bottom")   # layout 'bd' 순서
BORDER_VALS = {"single", "dotted", "dashed", "double", "dotDash", "dotDotDash", "thick", "triple", "wave"}


def _rgb(hexcolor):
    try:
        return RGBColor.from_string(hexcolor.upper()) if hexcolor else None
    except (ValueError, AttributeError):
        return None


def _cell_look(tcs, c: dict):
    """layout 칸의 배경('bg')·선('bd') → Word 칸 서식. 'bd' 가 없으면 표 기본선(Table Grid) 그대로,
    있으면 네 변을 원본대로 (None = 선 없음)"""
    bd, bg = c.get("bd"), _rgb(c.get("bg"))
    if not bd and not bg:
        return
    for tc in tcs:
        tcpr = tc.get_or_add_tcPr()
        if isinstance(bd, list) and len(bd) == 4:
            borders = OxmlElement("w:tcBorders")
            by_side = dict(zip(BORDER_SIDES, bd))
            for side in ("top", "left", "bottom", "right"):   # 스키마 순서 (틀리면 Word 가 못 엶)
                b = by_side[side]
                e = OxmlElement(f"w:{side}")
                if isinstance(b, list) and len(b) == 3 and b[0] != "none":
                    e.set(qn("w:val"), b[0] if b[0] in BORDER_VALS else "single")
                    # 굵기: 1/8 pt 단위, Word 가 받는 범위 2~96
                    e.set(qn("w:sz"), str(max(2, min(96, round(float(b[1] or 0.5) * 8)))))
                    e.set(qn("w:space"), "0")
                    e.set(qn("w:color"), str(_rgb(b[2]) or "000000"))
                else:
                    e.set(qn("w:val"), "nil")
                borders.append(e)
            _tcpr_put(tcpr, borders)
        if bg:
            shd = OxmlElement("w:shd")
            shd.set(qn("w:val"), "clear")
            shd.set(qn("w:color"), "auto")
            shd.set(qn("w:fill"), str(bg))
            _tcpr_put(tcpr, shd)


# w:tcPr 안 순서 (스키마): tcW, gridSpan, hMerge, vMerge, tcBorders, shd, noWrap, tcMar, textDirection, tcFitText, vAlign, hideMark
TCPR_ORDER = ["tcW", "gridSpan", "hMerge", "vMerge", "tcBorders", "shd", "noWrap", "tcMar",
              "textDirection", "tcFitText", "vAlign", "hideMark"]


def _tcpr_put(tcpr, el):
    """같은 요소가 있으면 바꾸고, 없으면 스키마 순서 자리에 넣음 (순서가 틀리면 Word 가 파일을 못 엶)"""
    name = el.tag.split("}")[1]
    old = tcpr.find(qn(f"w:{name}"))
    if old is not None:
        tcpr.replace(old, el)
        return
    later = TCPR_ORDER[TCPR_ORDER.index(name) + 1:]
    for child in tcpr:
        if child.tag.split("}")[1] in later:
            child.addprevious(el)
            return
    tcpr.append(el)


ALIGNS = {"c": WD_ALIGN_PARAGRAPH.CENTER, "r": WD_ALIGN_PARAGRAPH.RIGHT}
VALIGNS = {"c": WD_ALIGN_VERTICAL.CENTER, "b": WD_ALIGN_VERTICAL.BOTTOM}
CELL_PT = 9            # 원본 글자 크기를 모를 때
MIN_CELL_PT = 7        # 표를 쪽에 맞춰 줄여도 이보다 작게는 안 함
MAX_ROW_PT = 600       # 행 최소 높이 상한 (값이 어긋난 문서 대비)


def _margins(tag: str, pad) -> object | None:
    """[왼, 오른, 위, 아래] pt → Word 여백 요소(w:tblCellMar·w:tcMar). 값이 이상하면 None"""
    if not (isinstance(pad, list) and len(pad) == 4):
        return None
    try:
        left, right, top, bottom = (max(0.0, min(200.0, float(x))) for x in pad)
    except (TypeError, ValueError):
        return None
    el = OxmlElement(tag)
    for side, v in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):   # 스키마 순서
        e = OxmlElement(f"w:{side}")
        e.set(qn("w:w"), str(round(v * 20)))   # 1/20 pt
        e.set(qn("w:type"), "dxa")
        el.append(e)
    return el


def _spacing(run, pt: float):
    """자간(pt, 음수 = 좁게) → w:rPr/w:spacing (1/20 pt). rPr 안 순서를 지키려고 뒤에 올 요소 앞에 넣음"""
    rpr = run._r.get_or_add_rPr()
    old = rpr.find(qn("w:spacing"))
    if old is not None:
        rpr.remove(old)
    e = OxmlElement("w:spacing")
    e.set(qn("w:val"), str(round(pt * 20)))
    rpr.insert_element_before(e, *RPR_AFTER_SPACING)


# w:rPr 안에서 w:spacing 뒤에 와야 하는 요소들 (스키마 순서)
RPR_AFTER_SPACING = ("w:w", "w:kern", "w:position", "w:sz", "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr",
                     "w:shd", "w:fitText", "w:vertAlign", "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout",
                     "w:specVanish", "w:oMath")


def _cell_size(sz, scale: float) -> float:
    """칸 글자 크기: 원본 크기('sz')를 표 줄인 비율만큼 줄이고 0.5pt 단위로. 모르면 9pt"""
    try:
        v = float(sz) * scale
    except (TypeError, ValueError):
        return CELL_PT
    return max(MIN_CELL_PT, min(72, round(v * 2) / 2))


MAX_DEPTH = 3   # 칸 안의 표를 표로 그리는 깊이 (그보다 깊으면 줄 글)


def _table(doc, t: dict, box=None, avail: float = 0, depth: int = 0):
    """'[[표]]' 줄 → Word 표 (칸 병합 포함). 병합이 겹치는 등 문서 값이 어긋나면 그 병합만 건너뜀.
    box: 표를 넣을 곳 (없으면 문서 끝, 있으면 그 칸 안 = 칸 안의 표), avail: 쓸 수 있는 너비 pt (없으면 쪽 너비)"""
    from .docs import layout

    avail = avail or PAGE_WIDTH_PT

    nr, nc, cells = layout.grid(t["cells"], t.get("nr", 0), t.get("nc", 0))
    if not nr or not nc:
        return
    if nr * nc > MAX_TABLE_CELLS:
        # 예전에 저장한 표 모양 글에는 크기가 잘못 늘어난 표가 있을 수 있음 → 표로 만들지 않고 칸 글만 (서버가 멈추지 않게)
        _para(box or doc, layout.flat(layout.encode(nr, nc, cells)).strip("│ ").replace(" │ ", " | "), size=8)
        return
    table = (box or doc).add_table(rows=nr, cols=nc)
    table.style = "Table Grid"
    # table.cell(r, c) 는 부를 때마다 표 전체 칸을 다시 계산해 큰 서식 표에서 수십 초가 걸림 → 병합 전에 칸을 한 번에 받아 둠
    # (병합 영역끼리 겹치지 않으므로 아직 병합하지 않은 칸의 참조는 그대로 쓸 수 있음)
    grid_cells = [list(row.cells) for row in table.rows]
    widths = t.get("w")
    scale = 1.0
    if widths and len(widths) == nc:
        # 원본 열 너비(pt) 비율 그대로. 쪽 너비(여백 뺀 17cm)보다 넓으면 같은 비율로 줄임. 병합하면 칸 너비가 더해짐
        scale = min(1.0, avail / sum(widths))
        table.autofit = False
        for i, w in enumerate(widths):
            width = Pt(max(w * scale, 2))
            table.columns[i].width = width
            for row in grid_cells:
                row[i].width = width
    mar = _margins("w:tblCellMar", t.get("pd"))
    if mar is not None:   # 표 전체 칸 안 여백 (원본 표 안쪽 여백)
        tblpr = table._tbl.tblPr
        old = tblpr.find(qn("w:tblCellMar"))
        if old is not None:
            tblpr.remove(old)
        tblpr.insert_element_before(mar, "w:tblLook", "w:tblCaption", "w:tblDescription", "w:tblPrChange")
    heights = t.get("h")
    if heights and len(heights) == nr:
        # 원본 행 높이를 최소 높이로 (글이 더 많으면 Word 가 늘림). 표를 줄였으면 같은 비율로
        for row, h in zip(table.rows, heights):
            if h and h > 0:
                row.height = Pt(min(h * scale, MAX_ROW_PT))
                row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    head = t.get("hd")
    if isinstance(head, int) and 0 < head < nr:
        # 머리글 행 반복: 쪽이 넘어가면 위 head 개 행을 다시 보여 줌 (w:trPr 안 순서: … trHeight, tblHeader, …)
        for row in table.rows[:head]:
            trpr = row._tr.get_or_add_trPr()
            if trpr.find(qn("w:tblHeader")) is None:
                el = OxmlElement("w:tblHeader")
                later = [x for x in trpr if x.tag.split("}")[1] in ("tblCellSpacing", "jc", "hidden", "ins", "del", "trPrChange")]
                if later:
                    later[0].addprevious(el)
                else:
                    trpr.append(el)
    taken = set()
    for c in sorted(cells, key=lambda c: (c["r"], c["c"])):
        r0, c0 = c["r"], c["c"]
        span = {(r, k) for r in range(r0, r0 + c["rs"]) for k in range(c0, c0 + c["cs"])}
        if span & taken:
            continue
        taken |= span
        cell = grid_cells[r0][c0]
        if len(span) > 1 and r0 + c["rs"] <= nr and c0 + c["cs"] <= nc:
            _merge(grid_cells, r0, c0, c["rs"], c["cs"])
        # 병합해도 행마다 칸(tc)이 남음(세로 병합) → 배경·선은 그 칸들 모두에
        _cell_look([grid_cells[r][c0]._tc for r in range(r0, r0 + c["rs"])], c)
        if c.get("va") in VALIGNS:
            cell.vertical_alignment = VALIGNS[c["va"]]
        own = _margins("w:tcMar", c.get("pd"))
        if own is not None:
            _tcpr_put(cell._tc.get_or_add_tcPr(), own)
        try:
            ls = float(c.get("ls") or 0) * scale
        except (TypeError, ValueError):
            ls = 0
        if widths and len(widths) == nc:
            room = sum(widths[c0:c0 + c["cs"]]) * scale
        else:
            room = avail / nc * c["cs"]
        pad = c.get("pd") or t.get("pd") or [5.4, 5.4, 0, 0]
        try:
            room -= float(pad[0]) + float(pad[1])
        except (TypeError, ValueError, IndexError):
            pass
        _cell_body(doc, cell, c, scale, ls, max(room, 20), depth)
    if box is None:
        doc.add_paragraph()


def _merge(grid_cells, r0: int, c0: int, rs: int, cs: int):
    """칸 병합을 XML 로 바로: 행마다 첫 칸에 gridSpan(가로), 위 칸 vMerge=restart·아래 칸 vMerge=continue(세로),
    가로로 합쳐진 칸(tc)은 지움. python-docx 의 cell.merge 와 같은 결과지만 칸마다 표 전체를 다시 세지 않음.
    병합할 칸은 아직 아무것도 쓰지 않은 새 칸이라 옮길 내용이 없음. tcPr 안 순서는 python-docx 속성이 맞춰 줌"""
    for r in range(r0, r0 + rs):
        tc = grid_cells[r][c0]._tc
        for k in range(c0 + 1, c0 + cs):
            nxt = grid_cells[r][k]._tc
            if tc.width and nxt.width:
                tc.width = Length(tc.width + nxt.width)
            nxt.getparent().remove(nxt)
        if cs > 1:
            tc.grid_span = cs
        if rs > 1:
            tc.vMerge = ST_Merge.RESTART if r == r0 else ST_Merge.CONTINUE


def _slant(run, st: dict):
    """칸·부분 모양의 기울임('i')·밑줄('u', 홑줄) → Word 글자"""
    if st.get("i"):
        run.font.italic = True
    if st.get("u"):
        run.font.underline = True


def _cell_body(doc, cell, c: dict, scale: float, ls: float, room: float, depth: int):
    """칸 글을 문단으로. 칸 안의 표('tb', 글과 맞는 것만)는 그 줄들 대신 칸 안에 표로 (room: 칸 안 너비 pt)"""
    from .docs import layout

    color = _rgb(c.get("fg"))
    size = _cell_size(c.get("sz"), scale)
    align = ALIGNS.get(c.get("al"))
    lines = (c.get("t") or "").split("\n")
    inner = {e["at"]: e for e in layout.inner_tables(c)} if depth < MAX_DEPTH else {}
    # 줄마다 [(글, 모양)]: 부분 모양('rn')이 글과 맞으면 그대로, 아니면 칸 전체를 칸 모양으로
    rn = layout.runs(c)
    if rn is None:
        pieces = [[(line, c)] for line in lines]
    else:
        pieces = [[]]
        for r in rn:
            for k, part in enumerate(str(r.get("t") or "").split("\n")):
                if k:
                    pieces.append([])
                if part:
                    pieces[-1].append((part, r))
    first = cell.paragraphs[0]
    fresh = [first]   # 아직 글을 쓰지 않은 문단 (처음 문단, 표 뒤에 Word 가 붙이는 빈 문단)
    i = 0
    while i < len(lines):
        e = inner.get(i)
        if e is not None:
            if fresh and fresh[0] is first and i == 0:   # 칸이 표로 시작: 쓰지 않은 첫 빈 문단은 뺌
                first._p.getparent().remove(first._p)
            _table(doc, e["tbl"], box=cell, avail=room, depth=depth + 1)
            fresh = [cell.paragraphs[-1]]   # 칸 안 표 뒤 빈 문단 (Word 는 칸이 문단으로 끝나야 함) → 다음 줄을 여기에
            i += len(layout.inner_text(e["tbl"].get("cells") or []).split("\n"))
            continue
        p = fresh.pop() if fresh else cell.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        if align is not None:
            p.alignment = align
        for text, st in pieces[i] or [("", c)]:
            run = p.add_run(text)
            _slant(run, st)
            if st is c:
                _font(run, size=size, bold=True if c.get("b") else None)
                if color:
                    run.font.color.rgb = color
                if ls and -20 <= ls <= 20:
                    _spacing(run, ls)
            else:   # 부분 모양: 그 부분의 크기·굵기·색·자간·기울임·밑줄 (표를 줄였으면 크기·자간도 같은 비율)
                _font(run, size=_cell_size(st.get("sz"), scale), bold=True if st.get("b") else None)
                if _rgb(st.get("fg")):
                    run.font.color.rgb = _rgb(st.get("fg"))
                try:
                    run_ls = float(st.get("ls") or 0) * scale
                except (TypeError, ValueError):
                    run_ls = 0
                if run_ls and -20 <= run_ls <= 20:
                    _spacing(run, run_ls)
        i += 1


def _body(doc, text):
    """원문 그대로인 장·공통 양식. 표(│로 나뉜 줄)는 추출하면서 칸 모양을 잃었으므로 작은 글씨로 둠.
    '[작성 필요'·'[확인 필요]'로 시작하는 줄은 사람이 손볼 자리라 색으로 구분"""
    from .docs import layout

    table_lines = 0
    for line in (text or "").splitlines():
        if not line.strip():
            continue
        t = layout.decode(line)
        if t is not None:
            _table(doc, t)
        elif line.lstrip().startswith(("[작성 필요", "[확인 필요]")):
            _para(doc, line.strip(), color=GUIDE_COLOR, italic=True)
        elif "│" in line:
            cells = [c.strip() for c in line.split("│") if c.strip()]
            _para(doc, " | ".join(cells), size=8)
            table_lines += 1
        else:
            _para(doc, line.strip())
    return table_lines


def rfp_docx(draft, items, profile, sections, today) -> tuple[bytes, dict]:
    """제안요청서 전체 Word. 반환: (파일, {"table_lines": 원문 표 줄 수})"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK

    from . import rfpdoc

    doc = new_document()
    meta = draft.meta or {}
    # 표지
    for _ in range(6):
        doc.add_paragraph()
    _para(doc, draft.title, size=20, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(doc, "제 안 요 청 서", size=28, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    for _ in range(8):
        doc.add_paragraph()
    _para(doc, f"{today:%Y. %m.}", size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
    if meta.get("org"):
        _para(doc, meta["org"], size=16, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    # 목차
    _para(doc, "목   차", size=16, bold=True, align=WD_ALIGN_PARAGRAPH.CENTER)
    for i, s in enumerate(sections):
        _para(doc, f"{rfpdoc.roman(i)}. {s['title']}", size=12)
    stats = {"table_lines": 0}
    for i, s in enumerate(sections):
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
        heading(doc, f"{rfpdoc.roman(i)}. {s['title']}", level=1)
        if s["kind"] == "overview":
            basic, parts = rfpdoc.overview_parts(draft)
            heading(doc, "1. 사업 기본 정보", level=2)
            t = doc.add_table(rows=0, cols=2)
            t.style = "Table Grid"
            for label, value in basic:
                c = t.add_row().cells
                _write(c[0], label, label=True)
                _write(c[1], value or "[작성 필요]")
                c[0].width, c[1].width = Cm(4), Cm(13)
            for n, (title, text, guide) in enumerate(parts, start=2):
                heading(doc, f"{n}. {title}", level=2)
                if text:
                    for line in text.splitlines():
                        if line.strip():
                            _para(doc, line.strip())
                else:
                    _guide(doc, guide)
        elif s["kind"] == "requirements":
            heading(doc, "1. 요구사항 총괄표", level=2)
            t = doc.add_table(rows=1, cols=3)
            t.style = "Table Grid"
            for c, label in zip(t.rows[0].cells, ("요구사항 분류", "고유번호", profile.name_label)):
                _write(c, label, label=True)
            for it in items:
                c = t.add_row().cells
                _write(c[0], it.get_category_display())
                _write(c[1], profile.req_id(it.category, it.seq))
                _write(c[2], it.name)
            doc.add_paragraph()
            heading(doc, "2. 요구사항 상세", level=2)
            if any(getattr(it, "needs_check", False) for it in items):
                _para(doc, CHECK_NOTE, color=GUIDE_COLOR, italic=True)
            for it in items:
                requirement_table(doc, it, profile.req_id(it.category, it.seq), profile.name_label)
            if not items:
                _guide(doc, "요구사항을 초안 화면에서 추가하세요.")
        elif s["kind"] == "keep":
            stats["table_lines"] += _body(doc, s.get("body", ""))
        elif s["kind"] == "common":
            stats["table_lines"] += _body(doc, rfpdoc.fill(s.get("body", ""), draft))
        else:
            for line in (s.get("body") or "").splitlines():
                _guide(doc, line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), stats
