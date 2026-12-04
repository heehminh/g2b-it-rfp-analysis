"""
제안요청서 텍스트(extract.py 결과)에서 상세 요구사항 표를 행 단위로 뽑기

지원 양식
- A: │ 요구사항 분류 │ 기능요구사항 │ 요구사항 고유번호 │ SFR-001 │ 요구사항 명칭 │ ... │ 세부 내용 │ ...
     (항목명 앞에 ①②③ 번호가 붙는 변형 포함: │ ① 요구사항 분류 │ ...)
- B: │ 고유번호 │ MAR-001 │ 요구사항 명 │ ... │ 세부내용 │ ...   (분류 칸 없음 → ID 앞 3글자를 분류로)
- C: PDF 추출 텍스트처럼 표 구분선 없이 줄 단위로 나오는 형태
       요구사항 분류 기능 요구사항
       요구사항 고유번호 SFR-001
       요구사항 명 ... / 정의 ... / 세부\\n내용 ❍ ...

명령: python manage.py parse_reqs <제안요청서.txt> [--csv 출력.csv]
"""
import csv
import re
from pathlib import Path

ROW_SPLIT_A = re.compile(r"│\s*(?:[①-⑳]\s*)?요구사항 분류\s*│")
ROW_SPLIT_B = re.compile(r"│\s*고유번호\s*│(?=\s*[A-Z]{2,4}-\d{3})")
FIELD = {
    "분류": re.compile(r"^\s*([^│]+?)\s*│"),
    "ID": re.compile(r"(?:고유번호\s*│\s*|^\s*)([A-Z]{2,4}-\d{3}(?:\s*~\s*\d{3})?)"),
    "명칭": re.compile(r"요구사항\s*(?:명(?:칭)?|이름)\s*│\s*([^│]+)"),
    "정의": re.compile(r"정의\s*│\s*([^│]+)"),
}
DETAIL = re.compile(r"세부\s*내용")
ROW_SPLIT_C = re.compile(r"^요구사항\s*분류\s+(.+)\n요구사항\s*고유번호\s+([A-Z]{2,4}-\d{3})", re.M)
PAGE_MARK = re.compile(r"^=== \[p\.\d+\] ===$|^- \d+ -$", re.M)
BULLET = re.compile(r"❍|○|■|◦|•|￮|◯")  # ￮(U+FFEE 반각 흰 동그라미), ◯
ROMAN = "Ⅰ|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|Ⅷ|Ⅸ|Ⅹ"

COLUMNS = ["요구사항ID", "분류", "명칭", "정의", "세부항목수", "세부내용", "산출정보"]


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _row(req_id, category, name, definition, items, output):
    return {
        "요구사항ID": req_id, "분류": category, "명칭": name, "정의": definition,
        "세부항목수": len(items), "세부내용": "\n".join("· " + x for x in items), "산출정보": output,
    }


def _parse_layout_c(text):
    text = PAGE_MARK.sub("", text)
    ms = list(ROW_SPLIT_C.finditer(text))
    rows = []
    for i, m in enumerate(ms):
        body = text[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(text)]
        # 다음 대제목(Ⅴ. 등) 이후 내용은 잘라냄
        body = re.split(rf"\n\s*(?:{ROMAN})\s*[.\s]", body)[0]
        name = re.search(r"^요구사항\s*(?:명(?:칭)?|이름)\s+(.+)$", body, re.M)
        define = re.search(r"^정의\s+(.+)$", body, re.M)
        parts = re.split(r"세부\s*\n?\s*내용", body, maxsplit=1)
        detail = parts[1] if len(parts) > 1 else ""
        detail, _, output = detail.partition("산출정보")
        items = [clean(x) for x in BULLET.split(detail) if clean(x)]
        rows.append(_row(m.group(2), clean(m.group(1)),
                         clean(name.group(1)) if name else "", clean(define.group(1)) if define else "",
                         items, clean(output)))
    return rows


def parse(text: str) -> list[dict]:
    """요구사항 행 목록. 각 행의 키는 COLUMNS"""
    if not ROW_SPLIT_A.search(text) and not ROW_SPLIT_B.search(text) and ROW_SPLIT_C.search(text):
        return _parse_layout_c(text)
    layout_a = bool(ROW_SPLIT_A.search(text))
    rows = []
    for ch in (ROW_SPLIT_A if layout_a else ROW_SPLIT_B).split(text)[1:]:
        ch = re.split(rf"\n│ (?:{ROMAN}) │", ch)[0]
        rec = {k: (m.group(1) if (m := p.search(ch)) else "") for k, p in FIELD.items()}
        if not rec["ID"]:
            continue
        if not layout_a:
            rec["분류"] = rec["ID"][:3]
        parts = DETAIL.split(ch, maxsplit=1)
        detail = parts[1] if len(parts) > 1 else ""
        detail, _, output = detail.partition("산출정보")
        items = [clean(x).strip("│ ") for x in BULLET.split(detail.strip(" │\n")) if clean(x).strip("│ ")]
        rows.append(_row(clean(rec["ID"]), clean(rec["분류"]), clean(rec["명칭"]), clean(rec["정의"]),
                         items, clean(output.strip(" │"))))
    return rows


def summary(rows) -> str:
    by = {}
    for r in rows:
        by[r["요구사항ID"][:3]] = by.get(r["요구사항ID"][:3], 0) + 1
    return ", ".join(f"{k} {v}" for k, v in by.items())


def write_csv(rows, path: Path, org: str = "", biz: str = "") -> None:
    """엑셀에서 바로 열리는 CSV (utf-8-sig)"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["기관", "사업명", *COLUMNS])
        w.writeheader()
        for r in rows:
            w.writerow({"기관": org, "사업명": biz, **r})
