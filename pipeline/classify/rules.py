"""분류 규칙표와 판정 함수.

- 분야: 복수 허용. 분야별 키워드 점수가 기준(THRESHOLD) 이상이면 모두 붙이고, 점수순 첫 번째가 주 분야.
  어느 분야도 못 넘으면 ["기타"].
- 사업유형: 사업명의 성격어로 하나만.
- 기관유형: 기관명 접미사로 하나만.
규칙을 고치면 RULE_VERSION 을 올려 다시 분류한다.
"""
import re

RULE_VERSION = "0.1"
OTHER = "기타"
THRESHOLD = 2
DRAFT_FIELDS = ("ERP", "업무포털", "경영지원")   # 제안요청서 초안을 쓰는 분야 (동향은 정보화사업 전체)

# 분야 → [(패턴, 점수)], 제외 패턴. 제외 패턴이 걸리면 그 분야는 0점.
FIELD_RULES = {
    "ERP": {
        "words": [(r"ERP|전사적\s*자원", 3), (r"인사|급여|회계|재무|예산|물류|자산\s*관리", 1), (r"차세대", 1)],
        "exclude": r"",
    },
    "경영지원": {
        "words": [(r"경영\s*(?:지원|정보|관리)", 3), (r"그룹웨어|전자\s*결재|업무\s*지원|통합\s*업무|행정\s*정보\s*시스템", 2),
                  (r"인사|급여|회계|재무|예산", 1)],
        "exclude": r"",
    },
    "업무포털": {
        "words": [(r"업무\s*포털|내부\s*포털|사내\s*포털|그룹\s*포털|통합\s*포털|임직원\s*포털|직원\s*포털|인트라넷|EIP", 3), (r"포털", 1), (r"그룹웨어|전자\s*결재", 1)],
        "exclude": r"홈페이지|대민|민원\s*포털",
    },
    "정보계": {
        "words": [(r"정보계|데이터\s*웨어하우스|DW|BI(?![A-Za-z])|의사\s*결정\s*지원", 3), (r"통계|분석\s*시스템|빅데이터", 1)],
        "exclude": r"",
    },
    "정보시스템 구축·컨설팅": {
        "words": [(r"ISP|ISMP|BPR|PMO|정보화\s*전략", 3), (r"정보\s*시스템", 1), (r"구축|고도화|개발|전환|재구축", 1)],
        "exclude": r"유지\s*(?:보수|관리)|임차|라이[선센]스|(?:버스|도시|공간|지리|교통|주차)\s*정보|GIS",
    },
}
_FIELD_RE = {
    f: ([(re.compile(p, re.I), s) for p, s in r["words"]], re.compile(r["exclude"], re.I) if r["exclude"] else None)
    for f, r in FIELD_RULES.items()
}

# 사업유형: 위에서부터 먼저 맞는 것
BIZ_RULES = [
    ("인력지원", r"인력\s*(?:지원|파견|용역)|(?:전문|상주|투입)\s*인력|기술자\s*(?:지원|파견)|SW\s*기술자"),   # 요구사항 표 대신 투입 인력 조건을 적는 입찰
    ("감리", r"감리"),
    ("ISP·컨설팅", r"ISP|ISMP|BPR|컨설팅|정보화\s*전략|기본\s*계획|타당성"),
    ("라이선스·임차", r"라이[선센]스|임차|구독|SaaS"),
    ("유지보수·운영", r"유지\s*(?:보수|관리)|운영\s*(?:지원|관리|용역|위탁)|위탁\s*운영|점검"),
    ("고도화", r"고도화|재구축|차세대|개선|확장|전환"),
    ("신규 구축", r"구축|개발|도입|신규"),
]
_BIZ_RE = [(n, re.compile(p, re.I)) for n, p in BIZ_RULES]

# 기관유형: 이름이 정확히 맞는 예외표 → 접미사 규칙 순
ORG_EXACT = {"한국철도공사": "공공기관"}
ORG_RULES = [
    ("교육기관", r"교육청|교육지원청|대학교?$|대학교|학교$|교육원|연수원"),
    ("지자체", r"(?:특별|광역|특별자치)?(?:시|도)청?$|(?:^|\s)\S+(?:시|군|구)(?:청|\s|$)|특별시|광역시|특별자치"),
    ("공공기관", r"공사|공단|진흥원|연구원|재단|협회|공제회|센터|개발원|은행|보험"),
    ("중앙부처", r"^(?:\S*부|\S*처|\S*청|\S*위원회)$|^(?:감사원|국가정보원)$"),
]
_ORG_RE = [(n, re.compile(p)) for n, p in ORG_RULES]


def classify_fields(title: str, extra: str = "") -> list[str]:
    """분야 목록(점수 높은 순). extra 는 요구사항 명칭 같은 보조 텍스트(점수에 반영)."""
    text = f"{title or ''} {extra or ''}".strip()
    scored = []
    for field, (words, excl) in _FIELD_RE.items():
        if excl and excl.search(title or ""):
            continue
        score = sum(s for rx, s in words if rx.search(text))
        if score >= THRESHOLD:
            scored.append((score, field))
    if not scored:
        return [OTHER]
    scored.sort(key=lambda t: -t[0])  # 안정 정렬: 동점이면 FIELD_RULES 순서
    return [f for _, f in scored]


def classify_biz_type(title: str) -> str:
    for name, rx in _BIZ_RE:
        if rx.search(title or ""):
            return name
    return OTHER


def classify_org_type(org: str) -> str:
    org = (org or "").strip()
    if org in ORG_EXACT:
        return ORG_EXACT[org]
    for name, rx in _ORG_RE:
        if rx.search(org):
            return name
    return OTHER


def classify(title: str, org: str = "", extra: str = "") -> dict:
    fields = classify_fields(title, extra)
    return {"fields": fields, "primary_field": fields[0], "biz_type": classify_biz_type(title),
            "org_type": classify_org_type(org), "rule_version": RULE_VERSION}
