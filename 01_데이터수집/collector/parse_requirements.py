"""
제안요청서 텍스트(extract_text.py 결과)에서 상세 요구사항 표를 행 단위로 뽑아 CSV로 저장

사용 예:
    python -I parse_requirements.py "<제안요청서.txt>" "<출력.csv>" --org "포항테크노파크" --biz "ERP·그룹웨어 구축"

공공 제안요청서 표준 양식(요구사항 분류 │ 고유번호 │ 명칭 │ 정의 │ 세부 내용 │ 산출정보)을 전제로 합니다.
"""
import argparse
import csv
import re
from pathlib import Path

# 양식 A: │ 요구사항 분류 │ 기능요구사항 │ 요구사항 고유번호 │ SFR-001 │ 요구사항 명칭 │ ...
# 양식 B: │ 고유번호 │ MAR-001 │ 요구사항 명 │ ... │ 세부내용 │ ...   (분류 칸 없음)
#   (항목명 앞에 ①②③ 번호가 붙는 변형 포함: │ ① 요구사항 분류 │ ...)
ROW_SPLIT_A = re.compile(r"│\s*(?:[①-⑳]\s*)?요구사항 분류\s*│")
ROW_SPLIT_B = re.compile(r"│\s*고유번호\s*│(?=\s*[A-Z]{2,4}-\d{3})")
FIELD = {
    "분류": re.compile(r"^\s*([^│]+?)\s*│"),
    "ID": re.compile(r"(?:고유번호\s*│\s*|^\s*)([A-Z]{2,4}-\d{3}(?:\s*~\s*\d{3})?)"),
    "명칭": re.compile(r"요구사항\s*명(?:칭)?\s*│\s*([^│]+)"),
    "정의": re.compile(r"정의\s*│\s*([^│]+)"),
}
DETAIL = re.compile(r"세부\s*내용")

# 양식 C (PDF 추출 텍스트, 표 구분선 없음): 줄 단위
#   요구사항 분류 기능 요구사항
#   요구사항 고유번호 SFR-001
#   요구사항 명 ...
#   정의 ...
#   세부\n내용 ❍ ...
ROW_SPLIT_C = re.compile(r"^요구사항\s*분류\s+(.+)\n요구사항\s*고유번호\s+([A-Z]{2,4}-\d{3})", re.M)
PAGE_MARK = re.compile(r"^=== \[p\.\d+\] ===$|^- \d+ -$", re.M)


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def parse_layout_c(text, a):
    text = PAGE_MARK.sub("", text)
    ms = list(ROW_SPLIT_C.finditer(text))
    rows = []
    for i, m in enumerate(ms):
        body = text[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(text)]
        # 다음 대제목(Ⅴ. 등)이나 요구사항 섹션 이후 내용은 잘라냄
        body = re.split(r"\n\s*(?:Ⅰ|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|Ⅷ|Ⅸ|Ⅹ)\s*[.\s]", body)[0]
        name = re.search(r"^요구사항\s*명(?:칭)?\s+(.+)$", body, re.M)
        define = re.search(r"^정의\s+(.+)$", body, re.M)
        parts = re.split(r"세부\s*\n?\s*내용", body, maxsplit=1)
        detail = parts[1] if len(parts) > 1 else ""
        detail, _, output = detail.partition("산출정보")
        items = [clean(x) for x in re.split(r"❍|○|■|◦|•", detail) if clean(x)]
        rows.append({
            "기관": a.org, "사업명": a.biz,
            "요구사항ID": m.group(2), "분류": clean(m.group(1)),
            "명칭": clean(name.group(1)) if name else "", "정의": clean(define.group(1)) if define else "",
            "세부항목수": len(items),
            "세부내용": "\n".join("· " + x for x in items),
            "산출정보": clean(output),
        })
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--org", default="")
    ap.add_argument("--biz", default="")
    a = ap.parse_args()

    text = Path(a.src).read_text(encoding="utf-8")
    rows = []
    if not ROW_SPLIT_A.search(text) and not ROW_SPLIT_B.search(text) and ROW_SPLIT_C.search(text):
        rows = parse_layout_c(text, a)
        chunks = []
    else:
        layout_a = len(ROW_SPLIT_A.findall(text)) > 0
        chunks = (ROW_SPLIT_A if layout_a else ROW_SPLIT_B).split(text)[1:]
    for ch in chunks:
        # 다음 대제목(Ⅴ 등) 이후 내용은 잘라냄
        ch = re.split(r"\n│ (?:Ⅰ|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|Ⅷ|Ⅸ|Ⅹ) │", ch)[0]
        rec = {k: (m.group(1) if (m := p.search(ch)) else "") for k, p in FIELD.items()}
        if not rec["ID"]:
            continue
        if not layout_a:
            rec["분류"] = rec["ID"][:3]
        parts = DETAIL.split(ch, maxsplit=1)
        detail = parts[1] if len(parts) > 1 else ""
        detail, _, output = detail.partition("산출정보")
        items = [clean(x) for x in re.split(r"❍|○|■|◦|•", detail.strip(" │\n")) if clean(x).strip("│ ")]
        rows.append({
            "기관": a.org, "사업명": a.biz,
            "요구사항ID": clean(rec["ID"]), "분류": clean(rec["분류"]),
            "명칭": clean(rec["명칭"]), "정의": clean(rec["정의"]),
            "세부항목수": len(items),
            "세부내용": "\n".join("· " + i.strip("│ ") for i in items),
            "산출정보": clean(output.strip(" │")),
        })

    Path(a.dst).parent.mkdir(parents=True, exist_ok=True)
    with open(a.dst, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    by = {}
    for r in rows:
        by[r["요구사항ID"][:3]] = by.get(r["요구사항ID"][:3], 0) + 1
    print(f"{len(rows)}개 요구사항 -> {a.dst}")
    print("  " + ", ".join(f"{k} {v}" for k, v in by.items()))


if __name__ == "__main__":
    main()
