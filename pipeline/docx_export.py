"""초안 → Word(.docx). 요구사항 표는 초안 화면(제안요청서 요구사항 표 양식)과 같은 모양.

한글 글꼴: python-docx 의 font.name 은 영문 글꼴만 바꾸므로 w:eastAsia 도 따로 지정해야 한글이 대체 글꼴로 나오지 않음.
"""
import io

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

FONT = "맑은 고딕"
LABEL_FILL = "F2F2F2"

META_LABELS = [("org", "발주기관"), ("period", "사업기간"), ("budget", "사업예산"),
               ("manager_dept", "담당 부서"), ("manager_name", "담당자"), ("manager_contact", "연락처")]


def _font(run_or_style, size=None, bold=None):
    f = run_or_style.font
    f.name = FONT
    if size:
        f.size = Pt(size)
    if bold is not None:
        f.bold = bold
    rpr = run_or_style._element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia"):
        fonts.set(qn(attr), FONT)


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


def new_document() -> Document:
    doc = Document()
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


def requirement_table(doc, it, display_id: str, name_label: str):
    """초안 화면의 요구사항 표: 분류 / 고유번호 / 명칭 / 상세설명(정의·세부 내용) / 산출정보"""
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
    doc.add_paragraph()


def requirements_docx(draft, items, profile) -> bytes:
    doc = new_document()
    title = doc.add_paragraph()
    _font(title.add_run(f"요구사항 정의서 — {draft.title}"), size=16, bold=True)
    meta_table(doc, draft.meta or {})
    last = None
    for it in items:
        if it.category != last:
            heading(doc, f"{it.get_category_display()} ({it.category})", level=2)
            last = it.category
        requirement_table(doc, it, profile.req_id(it.category, it.seq), profile.name_label)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
