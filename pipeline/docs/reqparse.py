"""
제안요청서 텍스트(extract.py 결과)에서 상세 요구사항 표를 행 단위로 뽑기

지원 양식
- A: │ 요구사항 분류 │ 기능요구사항 │ 요구사항 고유번호 │ SFR-001 │ 요구사항 명칭 │ ... │ 세부 내용 │ ...
     (항목명 앞에 ①②③ 번호가 붙는 변형 포함: │ ① 요구사항 분류 │ ...)
- B: │ 고유번호 │ MAR-001 │ 요구사항 명 │ ... │ 세부내용 │ ...   (분류 칸 없음 → ID 앞 3글자를 분류로)
- D: │ 요구사항고유번호 │ SFR-MIS-001 │ 요구사항명 │ ... │ 분류 │ 기능 요구사항 │ ... │ 세부내용 │ ...
     (라벨이 붙여 쓰이고 번호에 중간 코드가 있으며, 분류는 같은 행 안의 '분류' 칸)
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
# SFR-001, SFR-01, SFR-MIS-001, SFR-기술서비스-001, 기능-001-공통
REQ_ID = r"(?:[A-Z]{2,4}|[가-힣]{2,6})(?:-[A-Za-z0-9가-힣]{2,10}){0,2}-\d{2,3}(?:-[가-힣A-Za-z0-9]{1,10})?"
ID_LABEL = r"요구사항\s*(?:고유\s*)?(?:번호|ID)"      # 요구사항 번호 / 요구사항번호 / 요구사항 고유번호 / 요구사항 ID
ROW_SPLIT_B = re.compile(rf"│\s*고유번호\s*│(?=\s*{REQ_ID})")
# D: 번호가 행 맨 앞. 라벨이 있거나(요구사항 번호 │ ID), 라벨 없이 번호 칸만 있고(ID │ SFR-001 / │ SER-003 │) 바로 뒤에 요구사항 명·분류 칸이 오는 행
ROW_SPLIT_D = re.compile(rf"│\s*{ID_LABEL}\s*│(?=\s*{REQ_ID})|│\s*(?:ID\s*│\s*)?(?={REQ_ID}\s*│\s*요구사항\s*(?:명|분류))")
# 양식 A: 분류 칸 바로 뒤에 번호 칸이 오는 행 (D와 구별: D는 번호가 행 맨 앞이고 분류는 그 뒤)
A_STRICT = re.compile(rf"│\s*(?:[①-⑳]\s*)?요구사항 분류\s*│[^│]*│\s*(?:[①-⑳]\s*)?{ID_LABEL}\s*│\s*{REQ_ID}")
FIELD = {
    "분류": re.compile(r"^\s*([^│]+?)\s*│"),
    "ID": re.compile(rf"(?:번호\s*│\s*|ID\s*│\s*|^\s*)({REQ_ID}(?:\s*~\s*\d{{3}})?)"),
    "명칭": re.compile(r"요구사항\s*(?:명(?:칭)?|이름)\s*│\s*([^│]+)"),
    "정의": re.compile(r"정의\s*│\s*([^│]+)"),
}
DETAIL = re.compile(r"세부\s*내용")
ROW_SPLIT_C = re.compile(rf"^요구사항\s*분류\s+(.+)\n요구사항\s*고유번호\s+({REQ_ID})", re.M)
# C2: 줄 단위 텍스트인데 번호가 먼저 나오는 형태 (요구사항 고유번호 SFR-001 / 요구사항 번호 ECR-001 / 요구사항<줄바꿈>고유번호 QUR-001 / 고유번호 SFR-009 분류 ...)
ROW_SPLIT_C2 = re.compile(rf"^(?:요구사항[ \t]*\n?[ \t]*)?(?:고유[ \t]*)?번호[ \t]+({REQ_ID})", re.M)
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


APPENDIX_LINE = re.compile(r"\n\s*[\[［]\s*(?:붙임|별지|별표|서식)")


def _line_body(text, ms, i):
    """줄 단위 양식(C, C2)에서 i번째 요구사항 본문. 다음 대제목(Ⅴ. 등) 이후는 잘라냄.
    마지막 요구사항은 문서 끝까지 이어지므로 [붙임 1] 같은 별지 제목에서 끊고,
    같은 문서의 가장 긴 다른 요구사항의 1.5배를 넘으면 그 길이 안의 마지막 줄바꿈에서 끊음"""
    m = ms[i]
    body = text[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(text)]
    body = re.split(rf"\n\s*(?:{ROMAN})\s*[.\s]", body)[0]
    if i == len(ms) - 1 and len(ms) > 1:
        body = APPENDIX_LINE.split(body, maxsplit=1)[0]
        limit = int(max(ms[k + 1].start() - ms[k].end() for k in range(len(ms) - 1)) * 1.5)
        if len(body) > limit:
            cut = body.rfind("\n", 0, limit)
            body = body[:cut if cut > 0 else limit]
    return body


def _parse_layout_c(text):
    text = PAGE_MARK.sub("", text)
    ms = list(ROW_SPLIT_C.finditer(text))
    rows = []
    for i, m in enumerate(ms):
        body = _line_body(text, ms, i)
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


def _parse_layout_c2(text):
    text = PAGE_MARK.sub("", text)
    ms = list(ROW_SPLIT_C2.finditer(text))
    rows = []
    for i, m in enumerate(ms):
        body = _line_body(text, ms, i)
        name = re.search(r"^(?:요구사항\s*)?명(?:칭)?\s+(.+)$", body, re.M)
        cat = re.search(r"분류\s+([^\n]+)", body[:300])
        define = re.search(r"^정의\s+(.+)$", body, re.M)
        parts = re.split(r"세부\s*\n?\s*내용", body, maxsplit=1)
        detail = parts[1] if len(parts) > 1 else ""
        detail, _, output = detail.partition("산출정보")
        items = [clean(x) for x in BULLET.split(detail) if clean(x)]
        rows.append(_row(m.group(1), clean(cat.group(1)) if cat else m.group(1)[:3],
                         clean(name.group(1)) if name else "", clean(define.group(1)) if define else "",
                         items, clean(output)))
    return rows


OUTPUT_CELL = re.compile(r"산출\s*정보\s*│")
# 마지막 행 뒤의 대제목 상자: '│ Ⅲ. 정보보안 준수', '│ 4 │ │ 제안서 작성요령'
TAIL_HEADING = re.compile(rf"\n│\s*(?:(?:{ROMAN})\s*\.|\d{{1,2}}\s*│\s*│)")


def _cut_tail(ch: str, others: list[str]) -> str:
    """마지막 요구사항 행 뒤에 붙은 본문(제안서 작성요령·별지·서식 등)을 잘라냄.
    다른 행은 다음 행이 시작하는 곳에서 끊기지만 마지막 행은 문서 끝까지 이어지기 때문.
    산출정보 칸이 있으면 그 줄 끝에서, 없으면 같은 문서의 다른 행이 차지한 줄 수만큼만 남김"""
    ch = TAIL_HEADING.split(ch, maxsplit=1)[0]
    m = OUTPUT_CELL.search(ch)
    if m:
        end = ch.find("\n", m.end())
        return ch if end == -1 else ch[:end]
    lines = max((c.rstrip("\n").count("\n") for c in others), default=0) + 1
    return "\n".join(ch.split("\n")[:lines])


def parse(text: str) -> list[dict]:
    """요구사항 행 목록. 각 행의 키는 COLUMNS"""
    if not ROW_SPLIT_A.search(text) and not ROW_SPLIT_B.search(text):
        if ROW_SPLIT_C.search(text):
            return _parse_layout_c(text)
        if not ROW_SPLIT_D.search(text) and len(ROW_SPLIT_C2.findall(text)) >= 3:
            return _parse_layout_c2(text)
    # 본문에 '요구사항 분류'라는 말이 한 번 나온다고 양식 A로 오판하지 않도록, 가장 많이 나오는 양식을 고름
    n_a, n_d, n_b = (len(x.findall(text)) for x in (A_STRICT, ROW_SPLIT_D, ROW_SPLIT_B))
    if n_a == 0 and n_d == 0 and n_b == 0:   # 번호 칸 모양이 다른 A (예: 번호 칸에 다른 라벨) — 예전 방식
        n_a = len(ROW_SPLIT_A.findall(text))
    layout_a = n_a > 0 and n_a >= n_d and n_a >= n_b
    layout_d = not layout_a and n_d > 0 and n_d >= n_b
    rows = []
    chunks = (ROW_SPLIT_A if layout_a else ROW_SPLIT_D if layout_d else ROW_SPLIT_B).split(text)[1:]
    for idx, ch in enumerate(chunks):
        ch = re.split(rf"\n│ (?:{ROMAN}) │", ch)[0]
        if idx == len(chunks) - 1:
            ch = _cut_tail(ch, chunks[:-1])
        rec = {k: (m.group(1) if (m := p.search(ch)) else "") for k, p in FIELD.items()}
        if not rec["ID"]:
            continue
        if layout_d:   # 분류는 같은 행 안의 '분류 │ ...' 칸, 없으면 번호 앞 3글자
            m = re.search(r"│\s*(?:요구사항\s*)?분류\s*│\s*([^│]+)", ch)
            rec["분류"] = m.group(1) if m else rec["ID"][:3]
        elif not layout_a:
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
