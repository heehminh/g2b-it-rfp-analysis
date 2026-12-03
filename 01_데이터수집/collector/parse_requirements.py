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

ROW_SPLIT = re.compile(r"│\s*요구사항 분류\s*│")
FIELD = {
    "분류": re.compile(r"^\s*([^│]+?)\s*│"),
    "ID": re.compile(r"고유번호\s*│\s*([A-Z]{2,4}-\d{3}(?:\s*~\s*\d{3})?)"),
    "명칭": re.compile(r"요구사항 명칭\s*│\s*([^│]+)"),
    "정의": re.compile(r"정의\s*│\s*([^│]+)"),
}


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--org", default="")
    ap.add_argument("--biz", default="")
    a = ap.parse_args()

    text = Path(a.src).read_text(encoding="utf-8")
    chunks = ROW_SPLIT.split(text)[1:]
    rows = []
    for ch in chunks:
        # 다음 대제목(Ⅴ 등) 이후 내용은 잘라냄
        ch = re.split(r"\n│ (?:Ⅰ|Ⅱ|Ⅲ|Ⅳ|Ⅴ|Ⅵ|Ⅶ|Ⅷ|Ⅸ|Ⅹ) │", ch)[0]
        rec = {k: (m.group(1) if (m := p.search(ch)) else "") for k, p in FIELD.items()}
        if not rec["ID"]:
            continue
        detail = ch.split("세부 내용", 1)[1] if "세부 내용" in ch else ""
        detail, _, output = detail.partition("산출정보")
        items = [clean(x) for x in re.split(r"❍|○|■", detail.strip(" │\n")) if clean(x).strip("│ ")]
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
