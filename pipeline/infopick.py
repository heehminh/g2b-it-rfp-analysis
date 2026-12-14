"""마법사 3단계(기본정보)의 짧은 칸 후보: 사업기간·사업예산·계약방식.

같은 분야(·사업유형) 비교 사업(gaps.pool, 요구사항 후보와 같은 사업들)에서 많이 나온 값을 3개까지 보여 주고
'1. 후보 / 2. 후보 / 3. 후보 / 직접입력' 중에서 고르게 한다 (2026-12-14 사용자 요청).
- 사업기간: 제안요청서 본문의 '사업기간 : 계약일로부터 6개월' 같은 줄. '계약일로부터 N개월'·'착수일로부터 N개월'로 맞춰 셈
- 계약방식: 공고의 입찰 방법(제한경쟁 등) + 제안요청서에 '협상에 의한 계약'·'적격심사'가 있는지
- 사업예산: 비교 사업 공고 금액의 하위 25%·중간·상위 25% (공고 금액은 주로 추정가격이라 부가세 별도일 수 있음)
세는 단위는 사업 (한 사업의 문서가 여럿이어도 한 번)
"""
import hashlib
import re
from collections import Counter

from django.core.cache import cache
from django.db.models import Count, Max

from . import gaps
from .models import Document, Notice

FIELDS = ("period", "budget", "contract_method")
TOP = 3
MIN_PROJECTS = 2           # 사업기간·계약방식은 두 곳 이상에서 나온 값만 (한 곳짜리는 우연)
CUSTOM = "__custom__"      # '직접입력'을 고른 값
CACHE_SECONDS = 6 * 3600

_PERIOD_HEAD = re.compile(r"사업\s*기간\s*[:：]?")
_PERIOD = re.compile(r"(계약|착수)\s*(?:체결)?\s*일?\s*(?:로\s*)?(?:부터|후)\s*(?:약\s*)?(\d{1,3})\s*(개월|일)")
_BID = {"제한경쟁": "제한경쟁입찰", "일반경쟁": "일반경쟁입찰", "지명경쟁": "지명경쟁입찰", "수의계약": "수의계약"}
_AWARD = (("협상에 의한 계약", re.compile(r"협상\s*에\s*의한\s*계약")), ("적격심사", re.compile(r"적격\s*심사")))

_DIGITS = "영일이삼사오육칠팔구"


def period_of(text: str) -> str:
    """제안요청서 본문에서 사업기간 ('계약일로부터 6개월'). 못 찾으면 ''"""
    for m in _PERIOD_HEAD.finditer(text):
        p = _PERIOD.search(text[m.end():m.end() + 40].split("\n")[0])
        if p:
            n = int(p.group(2))
            if (p.group(3) == "개월" and 1 <= n <= 60) or (p.group(3) == "일" and 30 <= n <= 1000):
                return f"{p.group(1)}일로부터 {n}{p.group(3)}"
    return ""


def contract_of(bid: str, text: str) -> str:
    """공고의 입찰 방법 + 본문의 낙찰자 결정 방법 ('제한경쟁입찰, 협상에 의한 계약')"""
    bid = _BID.get(bid.strip(), "")
    award = next((name for name, pat in _AWARD if pat.search(text)), "") if bid != "수의계약" else ""
    return ", ".join(x for x in (bid, award) if x)


def hangul_won(n: int) -> str:
    """1200000000 → '일십이억' (계약 서류 금액 표기: 자리마다 '일'을 붙여 씀)"""
    if n <= 0:
        return _DIGITS[0]
    out = []
    for unit, big in ((10 ** 12, "조"), (10 ** 8, "억"), (10 ** 4, "만"), (1, "")):
        part, n = divmod(n, unit)
        if not part:
            continue
        s = ""
        for d, small in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
            q, part = divmod(part, d)
            if q:
                s += _DIGITS[q] + small
        out.append(s + big)
    return "".join(out)


def budget_text(n: int) -> str:
    return f"금 {hangul_won(n)}원정(₩{n:,})"


def _round(n: int) -> int:
    """보기 좋게 반올림: 1억 이상은 천만 원, 그 아래는 백만 원 단위"""
    step = 10 ** 7 if n >= 10 ** 8 else 10 ** 6
    return max(step, round(n / step) * step)


def _quartiles(values: list[int]) -> list[int]:
    v = sorted(values)
    picks = [v[(len(v) - 1) * q // 4] for q in (1, 2, 3)]
    out = []
    for x in map(_round, picks):
        if x not in out:
            out.append(x)
    return out


def choices(system: str, biz_type: str, exclude=()) -> dict:
    """{'period': [(값, 설명)...], 'budget': [...], 'contract_method': [...]} — 칸마다 많이 나온 순으로 TOP 개까지.
    값이 없는 칸은 빈 목록 (그 칸은 직접입력만)"""
    projects, _ = gaps.pool([system], biz_type, gaps_min(), exclude)
    pks = sorted(p.pk for p in projects)
    # 문서를 새로 등록하면 (개수·최대 번호가 바뀌어) 다시 셈. 금액은 공고를 다시 받을 때만 바뀌므로 CACHE_SECONDS 뒤에 반영
    agg = Document.objects.filter(notice__project__in=pks).aggregate(n=Count("id"), top=Max("id"))
    key = "infopick:v1:" + hashlib.sha1(repr((pks, agg["n"], agg["top"])).encode()).hexdigest()
    hit = cache.get(key)
    if hit is not None:
        return hit
    period, contract = Counter(), Counter()
    texts = {}
    for pid, text in (Document.objects.filter(kind=Document.Kind.RFP, notice__project__in=pks, duplicate_of=None)
                      .exclude(text="").values_list("notice__project", "text")):
        texts.setdefault(pid, []).append(text)
    bids = {}
    for pid, bid in Notice.objects.filter(project__in=pks).exclude(contract_method="").values_list("project", "contract_method"):
        bids.setdefault(pid, bid)
    for pid in pks:
        docs = texts.get(pid, [])
        found = next((x for x in map(period_of, docs) if x), "")
        if found:
            period[found] += 1
        c = contract_of(bids.get(pid, ""), "\n".join(d[:30000] for d in docs))
        if c:
            contract[c] += 1
    amounts = [p.amount for p in projects if p.amount and p.amount >= 10 ** 6]
    qs = _quartiles(amounts) if len(amounts) >= MIN_PROJECTS else []
    labels = ("하위 25%", "중간값", "상위 25%") if len(qs) == 3 else ()
    budget = [(budget_text(x), f"비슷한 사업 {labels[i]}" if labels else "비슷한 사업 공고 금액") for i, x in enumerate(qs)]
    out = {
        "period": [(v, f"사업 {n}곳") for v, n in period.most_common(TOP) if n >= MIN_PROJECTS],
        "budget": budget[:TOP],
        "contract_method": [(v, f"사업 {n}곳") for v, n in contract.most_common(TOP) if n >= MIN_PROJECTS],
    }
    cache.set(key, out, CACHE_SECONDS)
    return out


def gaps_min() -> int:
    from .wizard import MIN_BIZ_POOL   # 요구사항 후보와 같은 비교 사업 (늦게 불러 순환 import 피함)
    return MIN_BIZ_POOL
