"""성능·보안·연계·데이터 이관·테스트·프로젝트 지원·품질 요구사항의 고르기 칸 (2026-12-14 사용자 요청: 수치·조건이 많은 분류는
몇 개만 고르면 문장이 만들어지게. 연계·데이터 이관·테스트·프로젝트 지원은 2026-12-15).

마법사 4단계에서 그 분류를 고르면 칸마다 '1. 후보 / 2. 후보 / 3. 후보 / 직접입력 / 정하지 않음'
(여럿 고를 수 있는 칸(multi)은 체크 + '그 밖에' 입력, 아무것도 안 고르면 정하지 않음).
고른 값은 Draft.meta["params"] 에 저장하고, 필수 골격 기본 문구(skeleton)의 자리에 넣음 — 마법사로 만들 때도,
나중에 빠진 요구사항 화면에서 골격을 추가할 때도. 정하지 않은 칸은 예전 문구 그대로('[발주기관 확정 필요: …]' 등).
다른 기관 제안요청서에서 가져온 세부내용에 고른 값과 다른 수치가 있으면 초안 점검이 알림(drafting.param_warnings).

후보 값: 실제 요구사항 세부내용에서 많이 나온 값 (사업 단위로 셈).
- 응답시간·로그인 실패 횟수·접속기록 보관 기간: 기관 규모와 상관없는 값이라 수집한 사업 전체에서
- 동시 접속자: 기관 규모에 따라 다르므로 같은 분야 비교 사업에서만 (도움말에 '다른 기관 값'이라고 알림)
- 2단계 인증 대상: 정해진 보기
- 연계 대상: 같은 분야 비교 사업의 '연계·연동·인터페이스' 줄에 많이 나오는 시스템 (정해 둔 낱말 목록 VOCAB 로 셈).
  수집한 자료의 연계(SIR) 분류는 '사용자 인터페이스' 요구사항이 섞여 있어 명칭으로는 못 셈
- 하자보수 기간·장애 조치 시간·교육 횟수: 수집한 사업 전체의 프로젝트 지원(PSR) 세부내용에서
- 테스트 종류·개통 기준·교육 대상: 정해진 보기
- 품질(QUR, 2026-12-15): 웹 접근성 수준·지원 브라우저·모바일 화면은 정해진 보기 (브라우저 순서는 품질 요구사항에
  나온 사업 수 순: Chrome 16·Edge 13·Safari 12·Firefox 10곳, 842개 사업 중) (테스트 종류 순서는 2026-12-15 테스트 요구사항에 나온 사업 수 순)
- 연계 방식·이관 범위·모의 이관 횟수: 정해진 보기 (세부내용에서 셀 만큼 나오지 않음: 2026-12-15 데이터 이관 4,602건 중 몇 건)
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
_KEEP = re.compile(r"접속\s*기록[^\n]{0,60}?(\d{1,2})\s*(년|개월)\s*이상")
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


def _norm_war(m) -> str:
    n, unit = int(m.group(1)), m.group(2)
    if unit == "개월":
        if n % 12:
            return ""
        n = n // 12
    return f"{n}년" if 1 <= n <= 5 else ""


def _norm_hour(m) -> str:
    n = int(m.group(1))
    return f"{n}시간 이내" if 1 <= n <= 72 else ""


def _norm_edu(m) -> str:
    n = int(m.group(1) or m.group(2))
    return f"{n}회 이상" if 1 <= n <= 10 else ""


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
    fixed: tuple = ()      # 정해진 보기 [(값, 설명)] (데이터에서 세지 않음). 값의 {system} 은 대상 시스템 이름으로
    help: str = ""
    multi: bool = False    # 여럿 고름 (값은 ', ' 로 이어 저장)
    line: re.Pattern | None = None   # 값을 셀 줄 (이 글 모양이 있는 줄만)
    warn: bool = True      # 초안 점검에서 다른 값을 알림 (도착·복구처럼 한 줄에 다른 뜻의 값이 같이 나오면 False)
    vocab: tuple = ()      # [(값, 글 모양)] 비교 사업의 연계 줄에서 셀 낱말 (multi 후보)
    top: int = TOP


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
# 연계 대상으로 셀 시스템 (2026-12-15 ERP·경영지원·업무포털·그룹웨어 비교 사업에서 확인)
VOCAB = (
    ("전자결재", r"전자\s*결재"), ("그룹웨어", r"그룹웨어"), ("메일", r"메일"), ("통합인증(SSO)", r"SSO|통합\s*인증|싱글\s*사인"),
    ("홈택스(전자세금계산서)", r"홈택스|전자\s*세금\s*계산서"), ("은행(펌뱅킹·법인카드)", r"펌\s*뱅킹|법인\s*카드|은행"),
    ("인사·급여", r"인사\s*[·,/]?\s*급여|인사\s*시스템"), ("온나라 문서유통", r"온\s*나라|문서\s*유통"),
    ("모바일(앱·메신저)", r"메신저|모바일\s*앱|푸시"), ("홈페이지·민원", r"홈페이지|민원"),
    ("국가재정(dBrain)", r"dBrain|디브레인|국가\s*재정"), ("e나라도움", r"e\s*-?\s*나라\s*도움"), ("나라장터", r"나라\s*장터"),
    ("사회보험(4대보험)", r"4대\s*보험|사회\s*보험"), ("RCMS", r"RCMS"), ("통합 데이터·BI", r"\bBI\b|데이터\s*허브|\bDW\b"),
)
_LINK_LINE = re.compile(r"연계|연동|인터페이스")
_WAR = re.compile(r"하자\s*(?:보수|보증|담보)[^\n]{0,30}?(\d{1,2})\s*(개월|년)")
_HOUR = re.compile(r"(\d{1,2})\s*시간\s*이내")
_EDU = re.compile(r"교육[^\n]{0,30}?(\d{1,2})\s*회|(\d{1,2})\s*회\s*(?:이상\s*)?(?:의\s*)?교육")
TEST_KINDS = ("통합", "단위", "성능·부하", "인수", "시스템", "제3자")   # 테스트 요구사항에 나온 사업 수 순 (2026-12-15)
A11Y_RULES = {   # 웹 접근성 보기 → 문장
    "웹 접근성 품질인증 취득": "「한국형 웹 콘텐츠 접근성 지침」을 준수하고 웹 접근성 품질인증을 받아야 함",
    "지침 준수 (자체 점검)": "「한국형 웹 콘텐츠 접근성 지침」을 준수하고 자체 점검 결과를 제출하여야 함",
}
MOBILE_RULES = {
    "반응형 화면 (PC·모바일 같이)": "PC와 모바일 기기에서 같은 업무를 볼 수 있도록 반응형 화면을 제공하여야 함",
    "모바일 전용 화면 따로": "주요 업무는 모바일 기기용 화면을 따로 제공하여야 함",
    "PC 화면만": None,
}
DEFECT_RULES = ("모든 결함을 조치한 뒤 개통", "치명·중대 결함을 모두 조치한 뒤 개통")

PARAMS += (
    Param("link_to", "SIR", "interface", "연계 대상 시스템", None, scope="pool", multi=True, top=8,
          vocab=tuple((v, re.compile(p)) for v, p in VOCAB),
          help="비슷한 사업의 연계 요구사항에 많이 나오는 시스템입니다 (괄호는 나온 사업 수). 없는 것은 '그 밖에'에 쉼표로 적으세요."),
    Param("link_how", "SIR", "interface", "연계 방식", None, multi=True, fixed=(
        ("API(REST 등)", "흔한 방식"), ("연계 솔루션(EAI·ESB)", "연계 대상이 많을 때"), ("DB 연계", "내부 시스템"),
        ("파일 전송", "대량·외부 기관"))),
    Param("mig_from", "DAR", "migration", "이관할 시스템", None, fixed=(
        ("현행 {system} 시스템", "흔한 기준"), ("현행 시스템 전체", "여러 시스템 통합"))),
    Param("mig_range", "DAR", "migration", "이관할 데이터 기간", None, fixed=(
        ("전체 데이터", "흔한 기준"), ("최근 5년 데이터", ""), ("최근 10년 데이터", ""))),
    Param("mig_trial", "DAR", "migration", "모의 이관 횟수", None, fixed=(
        ("3회 이상", "흔한 기준"), ("2회 이상", ""), ("1회 이상", "작은 사업"))),
    Param("test_kinds", "TER", "test", "실시할 테스트", None, multi=True, fixed=tuple((k, "") for k in TEST_KINDS),
          help="고른 순서와 상관없이 위 순서로 문장에 넣습니다. 없는 것은 '그 밖에'에 적으세요 (예: 회귀, 사용자)."),
    Param("defect", "TER", "test", "개통 기준", None, fixed=(
        (DEFECT_RULES[0], "흔한 기준"), (DEFECT_RULES[1], "경미한 결함은 일정 협의"))),
    Param("edu_who", "PSR", "education", "교육 대상", None, multi=True, fixed=(
        ("업무 사용자", ""), ("시스템 관리자", ""), ("현업 핵심 사용자", "먼저 배워 다른 사용자를 도움"))),
    Param("edu_count", "PSR", "education", "교육 횟수 (대상별)", _EDU, _norm_edu, standard=("1회 이상", "2회 이상", "3회 이상"),
          warn=False),
    Param("a11y", "QUR", "accessibility", "웹 접근성", None, fixed=(
        ("웹 접근성 품질인증 취득", "외부에 공개하는 서비스"), ("지침 준수 (자체 점검)", "내부 업무 시스템"))),
    Param("browsers", "QUR", "accessibility", "지원할 웹 브라우저", None, multi=True, fixed=(
        ("Chrome", ""), ("Edge", ""), ("Safari", "아이폰·맥"), ("Firefox", ""))),
    Param("mobile", "QUR", "accessibility", "모바일 화면", None, fixed=tuple(
        (k, why) for k, why in zip(MOBILE_RULES, ("흔한 방식", "", "모바일 문장을 넣지 않음")))),
    Param("warranty", "PSR", "warranty", "무상 하자보수 기간", _WAR, _norm_war, standard=("1년", "2년", "3년"),
          help="검수 완료일부터 셉니다."),
    Param("fix_time", "PSR", "warranty", "장애 조치 시간 (접수 후)", _HOUR, _norm_hour, warn=False,
          line=re.compile(r"장애|하자|복구|도착"), standard=("4시간 이내", "24시간 이내", "2시간 이내")),
)
BY_KEY = {p.key: p for p in PARAMS}


def _lines(text: str, p: Param):
    for line in (text or "").split("\n"):
        if p.key == "resp" and ("응답" not in line or _RESP_SKIP.search(line)):
            continue
        if p.line is not None and not p.line.search(line):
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
        Q(category__contains="성능") | Q(category__contains="보안") | Q(category__contains="지원")
        | Q(req_id__istartswith="PER") | Q(req_id__istartswith="SER") | Q(req_id__istartswith="PSR"))
    if project_pks is not None:
        qs = qs.filter(project__in=project_pks)
    keys = [p for p in PARAMS if p.pattern is not None and (p.scope == "pool") == (project_pks is not None)]
    seen = {p.key: set() for p in keys}
    if project_pks is not None:
        seen.update(_count_vocab(project_pks))
    for pid, cat, rid, detail in qs.values_list("project", "category", "req_id", "detail").iterator(chunk_size=5000):
        code = gaps.category_of(Requirement(category=cat, req_id=rid))
        for p in keys:
            if code != p.category:
                continue
            for v in values_in(detail, p):
                seen[p.key].add((pid, v))
    return {k: Counter(v for _, v in s) for k, s in seen.items()}


def _count_vocab(project_pks) -> dict[str, set]:
    """연계 대상: 비교 사업 요구사항(분류 가리지 않음)의 '연계·연동·인터페이스' 줄에 나오는 시스템 → {(사업, 값)}"""
    params = [p for p in PARAMS if p.vocab]
    seen = {p.key: set() for p in params}
    qs = Requirement.objects.filter(project__in=project_pks).filter(
        Q(name__regex=_LINK_LINE.pattern) | Q(detail__regex=_LINK_LINE.pattern))
    for pid, name, detail in qs.values_list("project", "name", "detail").iterator(chunk_size=5000):
        for line in f"{name}\n{detail}".split("\n"):
            if not _LINK_LINE.search(line):
                continue
            for p in params:
                for v, pat in p.vocab:
                    if pat.search(line):
                        seen[p.key].add((pid, v))
    return seen


def _cached(name: str, project_pks):
    qs = Requirement.objects.all() if project_pks is None else Requirement.objects.filter(project__in=project_pks)
    agg = qs.aggregate(n=Count("id"), top=Max("id"))
    key = f"reqparams:v3:{name}:" + hashlib.sha1(repr((project_pks, agg["n"], agg["top"])).encode()).hexdigest()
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
            rows = [(v.replace("{system}", system or "").replace("  ", " "), why) for v, why in p.fixed]
        else:
            rows = [(v, f"사업 {n}곳") for v, n in counts.get(p.key, Counter()).most_common(p.top) if n >= MIN_PROJECTS]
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
        if p.multi:   # 체크한 것 + '그 밖에' 칸에 쉼표로 적은 것
            got = list(data.get(f"param_{p.key}") or [])
            got += [x.strip() for x in re.split(r"[,，、]", data.get(f"param_{p.key}_text") or "") if x.strip()]
            v = ", ".join(dict.fromkeys(x.strip()[:60] for x in got if x.strip()))
        else:
            v = (data.get(f"param_{p.key}") or "").strip()
            if v == CUSTOM:
                v = (data.get(f"param_{p.key}_text") or "").strip()
        if v:
            out[p.key] = v[:300]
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
        elif topic_key == "interface":
            if values.get("link_how") and text.startswith("연계 대상 시스템별 연계 방식(API, DB, 파일 등)"):
                out.append((lv, text.replace("연계 방식(API, DB, 파일 등)", "연계 방식")))
                text, lv = f"연계 방식: {values['link_how']}", 1   # 아래 줄로 (괄호 안 괄호가 되지 않게)
            elif values.get("link_to") and "[발주기관 확정 필요: 내부·외부 연계 시스템 목록]" in text:
                text = text.replace("[발주기관 확정 필요: 내부·외부 연계 시스템 목록]", values["link_to"])
        elif topic_key == "migration":
            if text.startswith("이관 대상:") and (values.get("mig_from") or values.get("mig_range")):
                src = values.get("mig_from") or "[발주기관 확정 필요: 이관 대상 시스템]"
                rng = values.get("mig_range") or "[발주기관 확정 필요: 이관 기간(예: 최근 N년)]"
                text = f"이관 대상: {src}, {rng}"
            elif values.get("mig_trial") and "모의 이관을 3회 이상" in text:
                text = text.replace("모의 이관을 3회 이상", f"모의 이관을 {values['mig_trial']}")
        elif topic_key == "test":
            if values.get("test_kinds") and text.startswith("단위·통합·인수 테스트 계획을"):
                text = text.replace("단위·통합·인수 테스트", f"{_test_kinds(values['test_kinds'])} 테스트")
            elif values.get("defect") and text.startswith("테스트 결과 발견된 결함은"):
                out.append((lv, text))
                v = values["defect"]
                text = f"{v}하여야 함" if v in DEFECT_RULES else f"개통 기준: {v}"
        elif topic_key == "education":
            if text.startswith("사용자·운영자 교육 계획을") and (values.get("edu_who") or values.get("edu_count")):
                who = "·".join(x.strip() for x in values["edu_who"].split(",")) if values.get("edu_who") else "사용자·운영자"
                count = f"대상별 {values['edu_count']} " if values.get("edu_count") else ""
                text = f"{who} 교육 계획을 수립하여 발주기관 승인을 받고 {count}교육을 실시하여야 함"
        elif topic_key == "warranty":
            if values.get("warranty") and "검수 완료일로부터 12개월 동안" in text:
                text = text.replace("12개월", values["warranty"])
            elif values.get("fix_time") and "[발주기관 확정 필요: 도착·복구 시간] 이내" in text:
                text = text.replace("[발주기관 확정 필요: 도착·복구 시간] 이내", values["fix_time"])
        elif topic_key == "accessibility":
            if values.get("a11y") and text.startswith("「한국형 웹 콘텐츠 접근성 지침」을 준수하여야 함"):
                text = A11Y_RULES.get(values["a11y"]) or f"웹 접근성: {values['a11y']}"
            elif text.startswith("주요 웹 브라우저(Chrome, Edge 등)에서"):
                if values.get("browsers"):
                    text = text.replace("주요 웹 브라우저(Chrome, Edge 등)", f"웹 브라우저({values['browsers']})")
                if values.get("mobile"):
                    out.append((lv, text))
                    m = values["mobile"]
                    text = MOBILE_RULES[m] if m in MOBILE_RULES else f"모바일 화면: {m}"
                    if text is None:
                        continue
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


def _test_kinds(value: str) -> str:
    """'인수, 단위, 회귀' → '단위·인수·회귀' (정해 둔 종류는 TEST_KINDS 순서, 직접 적은 것은 뒤에. '테스트' 말은 뺌)"""
    got = [re.sub(r"\s*(?:테스트|시험)$", "", x.strip()) for x in value.split(",") if x.strip()]
    known = [k for k in TEST_KINDS if k in got]
    return "·".join(dict.fromkeys(known + [x for x in got if x not in TEST_KINDS]))


def topics_of(values: dict) -> set[str]:
    """값을 하나라도 정한 골격 주제"""
    return {BY_KEY[k].topic for k in values if k in BY_KEY}
