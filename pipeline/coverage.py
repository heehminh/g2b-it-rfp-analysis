"""사업 범위·목표 글과 요구사항 대조: 기본정보에 적은 말이 어느 요구사항에도 없으면 알려 줌.

'빠진 요구사항 점검'(gaps.find_gaps)은 비슷한 사업에 흔한 요구사항만 봐서, 이 사업에서만 적은 범위(모바일 결재·
경영정보 대시보드·관리회계·데이터 이관)가 빠져도 잡지 못했음 (2026-12-14 예시 초안 8번 검토 의견).

방법 (AI 없이): 범위·목표를 줄 → 쉼표·가운뎃점·'및' 으로 나눈 조각 → 낱말(조사·흔한 말 뗌). 조각의 낱말 중
초안 요구사항(명칭·정의·세부내용) 어디에도 없는 것이 있으면 그 조각이 빠진 것.
- 낱말은 같은 뜻 말도 찾음 ('재무회계' ← 전표·결산·재무제표). '계약직'이 '계약'으로 잡히지 않게 뒤에 붙은 글자를 봄.
- '연계'가 든 줄은 연계 요구사항(SIR)에서만 찾음 (기능 세부내용의 '급여 연계' 같은 말로 연계가 된 것처럼 보이지 않게).
"""
import re

SPLIT = re.compile(r"[,，·/\n]|\s및\s|\s그리고\s|\s또는\s")
PARTICLE = re.compile(r"(?:으로|에서|로|을|를|이|가|의|과|와|에|은|는|도|하여|하고)$")
# 낱말 끝에서 떼는 말 ('예산관리' → '예산', '철도운영정보시스템' → '철도운영정보')
SUFFIX = re.compile(r"(?:관리|모듈|업무|기능|시스템|체계)$")
# 어느 사업에나 붙는 말 (대조하지 않음)
STOP = {
    "구축", "모듈", "업무", "통합", "하나", "제공", "확보", "기반", "체계", "지원", "시스템", "기존", "내외부", "내부", "외부",
    "전사", "사용자", "운영자", "확장성", "안정성", "대응", "강화", "개선", "효율", "효율성", "실시간", "환경", "변화", "도입",
    "고도화", "개발", "운영", "유지보수", "수행", "구현", "적용", "마련", "추진", "기능", "관리", "정보", "서비스", "향상",
    "실현", "활용", "업무환경", "전체", "각종", "주요", "신규", "차세대", "등", "ERP", "erp", "통한", "위한", "위해", "대한",
    "단계", "기간", "연계", "확대", "확장", "축소", "사업", "범위", "목표", "조회", "등록", "처리",
}
# 같은 뜻으로 보는 말 (낱말 → 찾을 말들)
SYNONYMS = {
    "재무회계": ["재무회계", "전표", "결산", "재무제표", "회계"],
    "관리회계": ["관리회계", "원가계산", "원가배부", "원가관리", "원가 계산", "원가 배부"],   # 결산의 '원가보고서 조회'는 아님
    "인사급여": ["인사", "급여"],
    "구매": ["구매", "발주"],
    "자재": ["자재", "재고", "입고", "출고"],
    "대시보드": ["대시보드", "현황판", "경영정보"],
    "경영정보": ["경영정보", "대시보드", "경영현황"],
    "안정화": ["안정화", "시험운영", "안정화지원"],
    "이관": ["이관", "데이터전환", "데이터 전환"],
    "정합성": ["정합성", "무결성", "데이터 검증", "검증"],
    "인프라": ["인프라", "서버", "하드웨어", "클라우드"],
    "결재": ["결재"],
}
# 4글자 낱말이 두 말을 붙인 것이면 나눔 ('구매자재' → 구매, 자재)
PARTS = {"인사", "급여", "근태", "구매", "자재", "계약", "예산", "회계", "자산", "자금", "세무", "결산", "원가", "조직", "평가",
         "복무", "교육", "연금", "재무", "물류", "재고", "판매", "영업", "생산", "설비"}
# 낱말 바로 뒤에 붙어도 같은 말로 보는 글자 (그 밖의 한글이 붙으면 다른 말: '계약직', '급여일'은 '급여'로 침)
TAILS = ("관리", "정보", "업무", "시스템", "기능", "현황", "내역", "등록", "처리", "조회", "연계", "연동", "대장", "명세", "계획",
         "결과", "보고", "기준", "대사", "번호", "신청", "승인", "이력", "자료", "일", "서", "별", "용", "및", "을", "를", "이",
         "가", "의", "과", "와", "에", "은", "는", "으로", "로", "등", "통계", "분석", "작성")
_HANGUL = re.compile(r"[가-힣]")

# 낱말·줄 → 넣을 분류 (추가 단추에 씀)
CAT_HINTS = [
    (re.compile(r"이관|전환|정합성|데이터"), "DAR"),
    (re.compile(r"교육|안정화|매뉴얼|기술지원"), "PSR"),
    (re.compile(r"보안|개인정보|암호화|접근통제"), "SER"),
    (re.compile(r"성능|응답|동시"), "PER"),
    (re.compile(r"클라우드|인프라|서버|하드웨어|라이선스"), "ECR"),
]
LINK = re.compile(r"연계|연동|인터페이스")


def _tokens(chunk: str) -> list[str]:
    out = []
    for w in re.findall(r"[가-힣A-Za-z0-9]+", chunk):
        w = PARTICLE.sub("", w) if len(w) >= 3 else w
        if w in STOP:
            continue
        w2 = SUFFIX.sub("", w) if len(w) >= 4 else w
        if len(w2) < 2 or w2 in STOP:
            continue
        out.append(w2)
    return out


def _chunks(line: str) -> list[list[str]]:
    """줄 → 조각마다 낱말 목록. 두 말을 붙인 낱말('구매자재')은 조각을 나눔"""
    res = []
    for c in SPLIT.split(line):
        toks = _tokens(c)
        if len(toks) == 1 and len(toks[0]) == 4 and toks[0] not in SYNONYMS \
                and toks[0][:2] in PARTS and toks[0][2:] in PARTS:
            res += [[toks[0][:2]], [toks[0][2:]]]
        elif toks:
            res.append(toks)
    return res


def _found(term: str, text: str) -> bool:
    for t in SYNONYMS.get(term, [term]):
        for m in re.finditer(re.escape(t), text):
            rest = text[m.end():]
            if not rest or not _HANGUL.match(rest[0]) or rest.startswith(TAILS):
                return True
    return False


def _item_text(it) -> str:
    return " ".join([it.name or "", it.definition or "", it.detail or it.suggested_detail or ""])


def _category(line: str, terms: list[str]) -> str:
    if LINK.search(line):
        return "SIR"
    joined = " ".join(terms)
    for pat, cat in CAT_HINTS:
        if pat.search(joined):
            return cat
    return "SFR"


def scope_gaps(draft, items=None) -> list[dict]:
    """범위·목표 조각 중 요구사항에 없는 것. [{source, line, name, missing, category}]
    name: 추가할 요구사항 이름 후보(조각의 낱말), missing: 어느 요구사항에도 없는 낱말"""
    meta = draft.meta or {}
    items = list(items if items is not None else draft.items.all())
    all_text = "\n".join(_item_text(it) for it in items)
    sir_text = "\n".join(_item_text(it) for it in items if it.category == "SIR")
    out, seen = [], set()
    for key, source in (("scope", "사업 범위"), ("goal", "사업 목표")):
        for line in (meta.get(key) or "").splitlines():
            line = line.strip(" -·•◦○\t\r")
            if not line:
                continue
            link = bool(LINK.search(line))
            text = sir_text if link else all_text
            for toks in _chunks(line):
                name = " ".join(toks)
                if name in seen:
                    continue
                seen.add(name)
                missing = [t for t in toks if not _found(t, text)]
                if not missing:
                    continue
                if link:
                    name = f"{name} 연계"
                out.append({"source": source, "line": line, "name": name, "missing": missing,
                            "category": _category(line if link else "", toks), "link": link,
                            "no_sir": link and not sir_text})
    return out
