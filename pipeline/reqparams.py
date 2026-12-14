"""성능·보안 요구사항의 고르기 칸 (2026-12-14 사용자 요청: 수치·조건이 많은 분류는 몇 개만 고르면 문장이 만들어지게).

마법사 4단계에서 성능(PER)·보안(SER) 분류를 고르면 칸마다 '1. 후보 / 2. 후보 / 3. 후보 / 직접입력 / 정하지 않음'.
고른 값은 Draft.meta["params"] 에 저장하고, 필수 골격 기본 문구(skeleton)의 자리에 넣음 — 마법사로 만들 때도,
나중에 빠진 요구사항 화면에서 골격을 추가할 때도. 정하지 않은 칸은 예전 문구 그대로('[발주기관 확정 필요: …]' 등).
다른 기관 제안요청서에서 가져온 세부내용에 고른 값과 다른 수치가 있으면 초안 점검이 알림(drafting.param_warnings).

후보 값: 실제 요구사항 세부내용에서 많이 나온 값 (사업 단위로 셈).
- 응답시간·로그인 실패 횟수·접속기록 보관 기간: 기관 규모와 상관없는 값이라 수집한 사업 전체에서
- 동시 접속자: 기관 규모에 따라 다르므로 같은 분야 비교 사업에서만 (도움말에 '다른 기관 값'이라고 알림)
- 2단계 인증 대상: 정해진 보기
"""
import hashlib
import re
from collections import Counter
from dataclasses import dataclass

from django.core.cache import cache
from django.db.models import Count, Max, Q

from . import gaps
from .models import Requirement

CUSTOM = "__custom__"     # 직접입력
TOP = 3
MIN_PROJECTS = 2
CACHE_SECONDS = 6 * 3600

# 응답시간 줄에서 빼는 말: 대량 조회·보고서·배치는 기준 시간이 다르고, 오류·장애·복구는 화면 응답이 아님
_RESP_SKIP = re.compile(r"대량|보고서|배치|오류|장애|복구|백업")
_RESP = re.compile(r"(\d{1,2}(?:\.\d)?)\s*초\s*이내")
_CONC = re.compile(r"동시\s*(?:접속\s*)?(?:사용자|접속자|접속)[^\n\d]{0,15}?(\d{1,3}(?:,\d{3})*|\d+)\s*명")
_KEEP = re.compile(r"접속\s*기록[^\n]{0,40}?(\d{1,2})\s*(년|개월)\s*이상")
_FAIL = re.compile(r"(\d{1,2})\s*회\s*(?:이상\s*)?(?:연속\s*)?(?:로그인\s*)?(?:인증\s*)?실패|실패[^\n\d]{0,12}(\d{1,2})\s*회")


def _norm_resp(m) -> str:
    return f"{m.group(1)}초 이내"


def _norm_conc(m) -> str:
    n = int(m.group(1).replace(",", ""))
    return f"{n:,}명" if 10 <= n <= 1_000_000 else ""


def _norm_keep(m) -> str:
    n, unit = int(m.group(1)), m.group(2)
    if unit == "개월" and n % 12 == 0:   # 12개월 → 1년
        n, unit = n // 12, "년"
    if unit == "개월":   # 1년 미만은 개인정보 안전성 확보조치 기준(1년 이상)보다 짧아 후보로 안 냄
        return ""
    return f"{n}{unit}" if n else ""


def _norm_fail(m) -> str:
    n = int(m.group(1) or m.group(2))
    return f"{n}회" if 2 <= n <= 10 else ""


@dataclass(frozen=True)
class Param:
    key: str
    category: str       # 이 분류를 골라야 칸이 보임
    topic: str          # 값을 넣을 필수 골격 주제 (skeleton.TOPICS 키)
    label: str
    pattern: re.Pattern | None
    norm: object = None
    scope: str = "all"  # 후보를 셀 사업: all(전체) / pool(같은 분야 비교 사업)
    standard: tuple = ()   # 데이터가 모자랄 때 채우는 흔한 기준
    fixed: tuple = ()      # 정해진 보기 [(값, 설명)] (데이터에서 세지 않음)
    help: str = ""


PARAMS = (
    Param("resp", "PER", "response", "일반 조회·등록 화면 응답시간", _RESP, _norm_resp, standard=("3초 이내", "2초 이내", "5초 이내")),
    Param("conc", "PER", "concurrent", "동시 접속 사용자 수", _CONC, _norm_conc, scope="pool",
          help="비슷한 사업(다른 기관)의 값입니다. 우리 기관 사용자 수에 맞춰 직접 적는 것이 좋습니다."),
    Param("mfa", "SER", "access", "2단계 인증 대상", None, fixed=(
        ("관리자 등 중요 권한", "흔한 기준"), ("모든 사용자", "보안 강화"), ("외부(인터넷)에서 접속할 때", "원격 접속만"),
        ("적용 안 함", "문장을 넣지 않음"))),
    Param("fail", "SER", "access", "로그인 실패 시 계정 잠금 횟수", _FAIL, _norm_fail, standard=("5회", "3회")),
    Param("keep", "SER", "access", "접속 기록 보관 기간", _KEEP, _norm_keep, standard=("1년", "2년"),
          help="개인정보처리시스템은 1년 이상, 정보주체 5만 명 이상이거나 고유식별정보·민감정보를 처리하면 2년 이상 보관 "
               "(개인정보의 안전성 확보조치 기준)."),
)
BY_KEY = {p.key: p for p in PARAMS}


def _lines(text: str, p: Param):
    for line in (text or "").split("\n"):
        if p.key == "resp" and ("응답" not in line or _RESP_SKIP.search(line)):
            continue
        yield line


def values_in(text: str, p: Param) -> set[str]:
    """세부내용에서 이 칸의 값들 ('3초 이내' 등, 정규화)"""
    out = set()
    for line in _lines(text, p):
        for m in p.pattern.finditer(line):
            v = p.norm(m)
            if v:
                out.add(v)
    return out


def _count(project_pks) -> dict[str, Counter]:
    # 성능·보안일 수 있는 것만 읽음 (분류 글자에 '성능'·'보안'이 있거나 고유번호가 PER·SER). 정확한 분류는 아래 category_of 로
    qs = Requirement.objects.exclude(detail="").filter(
        Q(category__contains="성능") | Q(category__contains="보안") | Q(req_id__istartswith="PER") | Q(req_id__istartswith="SER"))
    if project_pks is not None:
        qs = qs.filter(project__in=project_pks)
    keys = [p for p in PARAMS if p.pattern is not None and (p.scope == "pool") == (project_pks is not None)]
    seen = {p.key: set() for p in keys}
    for pid, cat, rid, detail in qs.values_list("project", "category", "req_id", "detail").iterator(chunk_size=5000):
        code = gaps.category_of(Requirement(category=cat, req_id=rid))
        for p in keys:
            if code != p.category:
                continue
            for v in values_in(detail, p):
                seen[p.key].add((pid, v))
    return {k: Counter(v for _, v in s) for k, s in seen.items()}


def _cached(name: str, project_pks):
    qs = Requirement.objects.all() if project_pks is None else Requirement.objects.filter(project__in=project_pks)
    agg = qs.aggregate(n=Count("id"), top=Max("id"))
    key = f"reqparams:v1:{name}:" + hashlib.sha1(repr((project_pks, agg["n"], agg["top"])).encode()).hexdigest()
    got = cache.get(key)
    if got is None:
        got = _count(project_pks)
        cache.set(key, got, CACHE_SECONDS)
    return got


def choices(system: str, biz_type: str, cats, exclude=()) -> list[dict]:
    """고른 분류의 칸: [{"param", "rows": [(값, 설명)...]}]. 성능·보안을 안 골랐으면 그 칸은 없음"""
    wanted = [p for p in PARAMS if p.category in cats]
    if not wanted:
        return []
    counts = dict(_cached("all", None))
    if any(p.scope == "pool" for p in wanted):
        from .wizard import MIN_BIZ_POOL   # 요구사항 후보와 같은 비교 사업
        projects, _ = gaps.pool([system], biz_type, MIN_BIZ_POOL, exclude)
        counts.update(_cached("pool", sorted(x.pk for x in projects)))
    out = []
    for p in wanted:
        if p.fixed:
            rows = list(p.fixed)
        else:
            rows = [(v, f"사업 {n}곳") for v, n in counts.get(p.key, Counter()).most_common(TOP) if n >= MIN_PROJECTS]
            for v in p.standard:
                if len(rows) >= TOP:
                    break
                if v not in {x for x, _ in rows}:
                    rows.append((v, "흔한 기준"))
        out.append({"param": p, "rows": rows})
    return out


def picked(data: dict) -> dict:
    """폼 값에서 정한 칸만 {키: 값}. 라디오 '직접입력'이면 옆 칸에 적은 글"""
    out = {}
    for p in PARAMS:
        v = (data.get(f"param_{p.key}") or "").strip()
        if v == CUSTOM:
            v = (data.get(f"param_{p.key}_text") or "").strip()
        if v:
            out[p.key] = v[:100]
    return out


# 필수 골격 문구에 넣기: 주제마다 (원래 줄에 들어 있는 글, 값이 있을 때 바꿀 줄). 값이 없으면 원래 줄 그대로
def _mfa_line(v: str) -> str | None:
    if v == "적용 안 함":
        return None
    if v == "관리자 등 중요 권한":
        return "관리자 등 중요 권한은 2단계 인증을 적용하여야 함"
    if v == "모든 사용자":
        return "모든 사용자에게 2단계 인증을 적용하여야 함"
    if v == "외부(인터넷)에서 접속할 때":
        return "외부(인터넷)에서 접속할 때 2단계 인증을 적용하여야 함"
    return f"2단계 인증을 적용하여야 함 (적용 대상: {v})"


def apply(topic_key: str, lines: tuple, values: dict | None) -> tuple:
    """골격 주제의 (수준, 글) 줄에 고른 값을 넣음. 값이 없으면 lines 그대로"""
    values = values or {}
    out = []
    for lv, text in lines:
        if topic_key == "response" and values.get("resp") and text.startswith("일반 조회·등록 화면은"):
            text = f"일반 조회·등록 화면은 {values['resp']}에 응답하여야 함"
        elif topic_key == "concurrent" and values.get("conc") and "[발주기관 확정 필요: 동시 접속 사용자 수]명" in text:
            text = text.replace("[발주기관 확정 필요: 동시 접속 사용자 수]명", values["conc"])
        elif topic_key == "access":
            if "2단계 인증" in text and "mfa" in values:
                text = _mfa_line(values["mfa"])
                if text is None:
                    continue
            elif "로그인 실패 횟수 제한" in text and values.get("fail"):
                text = text.replace("로그인 실패 횟수 제한", f"로그인 {values['fail']} 연속 실패 시 계정 잠금")
            elif "[발주기관 확정 필요: 보관 기간]" in text and values.get("keep"):
                text = text.replace("[발주기관 확정 필요: 보관 기간]", values["keep"])
        out.append((lv, text))
    return tuple(out)


def topics_of(values: dict) -> set[str]:
    """값을 하나라도 정한 골격 주제"""
    return {BY_KEY[k].topic for k in values if k in BY_KEY}
