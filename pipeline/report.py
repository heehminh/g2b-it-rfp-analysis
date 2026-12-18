"""월간 동향 리포트 (2부)

1부 'IT 산업 동향 키워드' = IT 뉴스 기사의 업계 동향 용어 워드클라우드 (newstrend.cloud, data["news"])
2부 '타 기관 제안요청서 요구사항 동향' = 제안요청서 요구사항 키워드 변화 (아래)

- 읽는 사람: 제안요청서(RFP)를 쓰는 발주 담당자. "다른 기관 RFP에서 요구사항이 어떻게 바뀌나 → 내 RFP에 뭘 넣고 뺄까"
- 동향은 분야 제한 없이 정보화사업 전체(요구사항을 읽어 둔 사업)를 기준으로 계산한다. (초안 작성만 ERP·업무포털·경영지원으로 한정)
- 키워드 변화 = 최근 N개월(그 달 포함) 사업의 기능 요구사항(SFR) 명칭 vs 그 앞 3개월. 한 사업 안에서 여러 번 나와도 한 번으로 센다.
- 결과는 JSON 으로 Report 에 저장해 두고(그 시점의 모습 그대로 보존), 화면은 저장된 것만 읽는다.
"""
import re
from pathlib import Path
from collections import Counter, defaultdict
from datetime import date, timedelta

from django.db.models import Count
from django.utils import timezone


from . import glossary, hotterms
from .gaps import category_of
from .classify.sectors import EXCLUDE as SECTOR_EXCLUDE, HINT as SECTOR_HINT, NAMES as SECTOR_NAMES, classify_sector
from .models import Notice, Project, Report, Requirement

WINDOWS = (3, 6, 12)  # 키워드 비교 구간(개월) 후보: 구간마다 사업이 SMALL_SAMPLE 개 이상 되는 가장 짧은 것을 고름
SMALL_SAMPLE = 30     # 구간별 사업이 이보다 적으면 '표본이 작다'고 화면에 표시
MIN_DOCS = 2          # 키워드가 최소 몇 개 사업에 있어야 목록에 올리나
TOP_KEYWORDS = 10
EXAMPLES = 3          # 키워드마다 보여 줄 실제 요구사항 예시 수
WORDS_FILE = Path(__file__).with_name("report_words.txt")
COMMON_SHARE = 10     # 이전·최근 구간 둘 다 사업의 이 % 이상에 나오는 말은 '늘 쓰는 말'로 보고 변화 목록에서 뺌
EXCERPT = 140         # 요구사항 본문 발췌 길이

# 요구사항 어디에나 나오는 말 (키워드로서 의미 없음)
STOP = set("""요구사항 시스템 기능 지원 관리 제공 구축 사업 정보 서비스 사용 위한 대한 관련 통한 수행 운영 개발 방안 계획 내용
대상 필요 이상 이하 가능 경우 모든 각종 해당 따른 기반 방식 업무 처리 결과 자료 구성 확인 작성 적용 포함 제시 반영 구현 설계 이용
요구 항목 현황 목적 범위 절차 기준 수준 체계 프로그램 소프트웨어 시스템의 데이터 서버 화면 기관 담당자 사용자 시스템은 시스템을 요구사항은
요구사항을 정의 일반사항 사항 준수 수립 제출 확보 세부 일반 공통 기타 전체 부분 단위 형태 구분 방법 제안 제안사 사업자 발주 발주기관 계약 이행 협의 및 등
제안요청서 요건 공통사항 교육계획 무상 하자보수 운영조건 활용
관한 추진 개최 한계 의무 기존 확대 종료 일정 업무수행 사업수행""".split())
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9+#.\-]{1,}|[가-힣]{2,}")
# 끝에 붙는 조사·어미를 대충 떼어 같은 말로 묶음 (길이가 3 이상일 때만)
_JOSA = re.compile(r"(?:으로|에서|에게|까지|부터|이며|하여|하고|하는|되는|된|할|함|의|은|는|이|가|을|를|에|와|과|로|도|만)$")


def load_words(path=None) -> dict:
    """report_words.txt → {"common": set, "watch": list, "alias": dict}. 파일이 없거나 깨져도 빈 등록부로 동작"""
    out = {"common": set(), "watch": [], "alias": {}}
    try:
        text = (path or WORDS_FILE).read_text(encoding="utf-8")
    except OSError:
        return out
    sec = None
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line[1:-1].strip()
            continue
        norm = lambda w: w.strip().upper() if w.strip().isascii() else w.strip()
        if sec == "alias" and "=" in line:
            a, b = line.split("=", 1)
            out["alias"][norm(a)] = norm(b)
        elif sec == "common":
            out["common"].add(norm(line))
        elif sec == "watch" and norm(line) not in out["watch"]:
            out["watch"].append(norm(line))
    return out


WORDS = load_words()


def month_start(month: str) -> date:
    y, m = month.split("-")
    return date(int(y), int(m), 1)


def add_months(d: date, n: int) -> date:
    i = d.year * 12 + d.month - 1 + n
    return date(i // 12, i % 12 + 1, 1)


def month_str(d: date) -> str:
    return f"{d.year}-{d.month:02d}"


def raw_tokens(text: str) -> list:
    return _TOKEN.findall(text or "")


def tokens(text: str, vocab=None) -> set:
    """키워드 집합. vocab(말뭉치에 단어로 나온 말 집합)이 있으면, 조사를 뗀 어간이 vocab 에 있을 때만 뗀다
    ('기대효과'의 '과'를 조사로 오인해 '기대효'로 자르지 않도록). vocab 이 없으면 늘 뗀다."""
    out = set()
    for t in raw_tokens(text):
        if t[0].isascii():
            t = t.upper().rstrip(".-")
        elif len(t) >= 3:
            stem = _JOSA.sub("", t)
            if stem != t and (vocab is None or stem in vocab or len(t) - len(stem) > 1):
                t = stem
        t = WORDS["alias"].get(t, t)
        if len(t) >= 2 and t not in STOP:
            out.add(t)
    return out


# 세부내용 원문의 글머리표 ('ㅇ 주요 서비스는 …', '… 지원 ㅇ 백업은 …'): 맨 앞은 지우고, 중간 것은 ' · ' 로
_LEAD_BULLET = re.compile(r"^(?:(?:[◦○￮❍•·■□◯●▪∘-]|ㅇ(?=\s))\s*)+")
_MID_BULLET = re.compile(r"\s+(?:[◦○￮❍•■□◯●▪∘]|ㅇ)\s+")


def clean_bullets(text: str) -> str:
    """요구사항 예시 글의 글머리표 정리 (리포트 화면·AI 해설 입력). 예전에 저장한 리포트에도 화면에서 씀"""
    t = re.sub(r"\s+", " ", text or "").strip()
    return _MID_BULLET.sub(" · ", _LEAD_BULLET.sub("", t)).strip()


def _excerpt(text: str) -> str:
    t = clean_bullets(text)
    return t if len(t) <= EXCERPT else t[:EXCERPT].rstrip() + "…"


def _requirement_docs(projects, sfr_only: bool):
    """(사업 id → 요구사항 명칭에서 나온 키워드 집합, 키워드 → [(사업 id, 요구사항 명칭, 본문 발췌)...], 요구사항 수)
    정의 문장은 상투어가 많아 쓰지 않는다. 예시는 사업이 겹치지 않게 키워드마다 EXAMPLES 개까지."""
    docs = defaultdict(set)
    examples = defaultdict(list)
    n_req = 0
    rows = list(Requirement.objects.filter(project__in=projects).only("project_id", "name", "category", "req_id", "definition", "detail"))
    # 조사를 뗄지 가르는 기준: 그 어간이 요구사항 명칭에 단어로 따로 나오는가 (등록한 말도 포함)
    vocab = set(WORDS["common"]) | set(WORDS["watch"]) | set(WORDS["alias"].values())
    for r in rows:
        vocab.update(t for t in raw_tokens(r.name) if not t[0].isascii())
    for r in rows:
        if sfr_only and category_of(r) != "SFR":
            continue
        n_req += 1
        toks = tokens(r.name, vocab)
        docs[r.project_id] |= toks
        for t in toks:
            ex = examples[t]
            if len(ex) < EXAMPLES and all(e[0] != r.project_id for e in ex):
                ex.append((r.project_id, (r.name or "").strip(), _excerpt(r.definition or r.detail)))
    return docs, examples, n_req


def watch_terms() -> list[tuple]:
    """리포트의 업계 동향 용어 = IT 용어 사전. 업계 동향 용어(IT 뉴스에서 뽑아 DB에 둔 것, 관리 화면에서 '제외' 가능)를 쓰고,
    아직 하나도 가져오지 않았으면 기본 사전(glossary.BUILTIN)으로 대신한다. 반환: [(용어, [별칭들])]
    report_words.txt 의 [watch] 는 더 쓰지 않는다 (용어는 사전에서 관리)."""
    terms = hotterms.active_terms() or [t for t in glossary.load_terms() if t[2] != "업무시스템"]
    return [(name, aliases) for name, aliases, _cat in terms if not hotterms.is_noise(name)]   # '통해 AI'·'비상' 같은 잡음 꼴은 뺌


def without_ignored_watch(data: dict) -> dict:
    """저장된 리포트 data 에서 만든 뒤 '제외'한 업계 동향 용어를 2부 비교(keywords·keywords_all·by_biz 의 watch)에서 뺀 사본.
    1부는 newstrend.without_ignored 가 같은 일을 함. 화면과 AI 해설이 이것을 씀"""
    from .models import HotTerm
    kws = [data.get("keywords") or {}, data.get("keywords_all") or {}, *(data.get("by_biz") or {}).values()]
    ps = data.get("prespec") or {}
    names = {r["k"] for k in kws for r in k.get("watch", [])} | {t["k"] for t in ps.get("terms", [])}
    gone = set(HotTerm.objects.filter(status=HotTerm.Status.IGNORED, name__in=names).values_list("name", flat=True)) if names else set()
    if not gone:
        return data
    strip = lambda k: {**k, "watch": [r for r in k.get("watch", []) if r["k"] not in gone]} if k else k
    out = {**data, "keywords": strip(data.get("keywords")), "keywords_all": strip(data.get("keywords_all"))}
    if data.get("by_biz"):
        out["by_biz"] = {b: strip(k) for b, k in data["by_biz"].items()}
    if ps:                                      # T-5 본공고 전 사업의 용어
        out["prespec"] = {**ps, "terms": [t for t in ps.get("terms", []) if t["k"] not in gone],
                          "rows": [{**r, "terms": [t for t in r.get("terms", []) if t not in gone]} for r in ps.get("rows", [])]}
    return out


def _watch_hits(projects, sfr_only: bool, compiled) -> dict:
    """용어 → {사업 id: (요구사항 명칭, 용어 둘레 본문)}. 요구사항 명칭·정의·세부내용에서 찾고, 한 사업은 한 번만 센다"""
    hits = {name: {} for name, _c, _r in compiled}
    for r in Requirement.objects.filter(project__in=projects).only("project_id", "name", "category", "req_id", "definition", "detail"):
        if sfr_only and category_of(r) != "SFR":
            continue
        text = " ".join(x for x in (r.name, r.definition, r.detail) if x)
        for name, _c, rx in compiled:
            m = rx.search(text) if r.project_id not in hits[name] else None
            if m:
                around = text[max(m.start() - EXCERPT // 2, 0):m.end() + EXCERPT // 2]
                hits[name][r.project_id] = ((r.name or "").strip(), _excerpt(around))
    return hits


def _join(rows, n=5):
    return "·".join(r["k"] for r in rows[:n])


def _headline(g, n_cur, n_prev, months) -> list:
    """키워드 변화를 한눈에 읽도록 풀어 쓴 문장들 (숫자는 사업 수 기준)"""
    out = []
    w = [r for r in g.get("watch", []) if r["cur"] > r["prev"]]
    if w:
        out.append("업계 동향 용어 중 늘어난 것: " + ", ".join(f"{r['k']}({r['prev']:,}→{r['cur']:,}개 사업)" for r in w[:6]) + ".")
    if g["new"]:
        top = g["new"][0]
        out.append(f"새로 등장한 키워드는 {_join(g['new'])} 등입니다. 그중 가장 많은 것은 '{top['k']}' — 최근 {n_cur:,}개 사업 중 "
                   f"{top['cur']:,}개({top['share_cur']}%)에 나오고, 이전 {months}개월 {n_prev:,}개 사업에는 없었습니다.")
    if g["up"]:
        top = g["up"][0]
        out.append(f"비중이 늘어난 키워드는 {_join(g['up'])} 등입니다. 가장 크게 오른 것은 '{top['k']}' — {top['share_prev']}%에서 "
                   f"{top['share_cur']}%로 {top['diff']}%p 올랐습니다.")
    if g["down"]:
        top = g["down"][0]
        out.append(f"비중이 줄어든 키워드는 {_join(g['down'])} 등입니다. 가장 크게 내린 것은 '{top['k']}' — {top['share_prev']}%에서 "
                   f"{top['share_cur']}%로 {-top['diff']}%p 내려갔습니다.")
    if g["gone"]:
        out.append(f"이전에는 {MIN_DOCS}개 이상 사업에 있었지만 최근에는 나오지 않은 키워드는 {_join(g['gone'])} 등입니다.")
    return out


APART = ("유지보수·운영", "인력지원")     # 동향에서 빼는 사업유형: 구축·고도화 RFP 와 요구사항이 달라(점검·장애·투입인력 등) 섞이면 키워드가 흐려짐


def _out_of_scope(qs) -> list:
    """동향에서 빼는 분야(sectors.EXCLUDE: 교육·학사 등) 사업의 pk. 분야는 사업명으로 그때그때 판정"""
    return [pk for pk, name, d, o in qs.values_list("pk", "name", "demand_org", "org") if classify_sector(name, d or o) in SECTOR_EXCLUDE]


BUILD = ("신규 구축", "고도화")   # 2부 키워드 비교의 기본 사업유형 (ISP·감리는 요구사항이 '분석·목표모델·감리 대응' 같은 과업이라 섞으면 구성 효과가 생김)
OTHER_BIZ = ("ISP·컨설팅", "감리")   # 따로 비교해 '자세히 보기' 카드로


def _queries(month_d: date, months: int, maint: bool | None = None, biz: tuple | None = None):
    """maint=False 이면 동향 범위만: 유지보수·인력지원 사업과 동향 대상이 아닌 분야(교육·학사·공간정보·안전·재난) 제외 (None=전체).
    biz 를 주면 그 사업유형만"""
    cur_b, prev_b = add_months(month_d, -(months - 1)), add_months(month_d, -(2 * months - 1))
    base = Project.objects.filter(requirements__isnull=False).distinct()
    if biz:
        base = base.filter(biz_type__in=biz)
    if maint is False:
        base = base.exclude(biz_type__in=APART)
        base = base.exclude(pk__in=_out_of_scope(base))
    return (cur_b, prev_b, base.filter(first_seen__gte=cur_b, first_seen__lt=add_months(month_d, 1)),
            base.filter(first_seen__gte=prev_b, first_seen__lt=cur_b))


def pick_window(month_d: date, maint: bool | None = None, biz: tuple | None = None) -> int:
    """구간마다 사업이 충분한 가장 짧은 비교 구간. 어느 것도 충분하지 않으면 가장 긴 것(표본은 작다고 표시)"""
    for m in WINDOWS:
        _, _, c, p = _queries(month_d, m, maint, biz)
        if min(c.count(), p.count()) >= SMALL_SAMPLE:
            return m
    return WINDOWS[-1]


def keyword_change(month_d: date, sfr_only: bool = False, months: int | None = None, maint: bool | None = None,
                   biz: tuple | None = None) -> dict:
    months = months or pick_window(month_d, maint, biz)
    cur_b, prev_b, cur_q, prev_q = _queries(month_d, months, maint, biz)
    cur, cur_ex, cur_req = _requirement_docs(cur_q, sfr_only)
    prev, prev_ex, prev_req = _requirement_docs(prev_q, sfr_only)
    n_cur, n_prev = len(cur), len(prev)
    c_cur = Counter(t for s in cur.values() for t in s)
    c_prev = Counter(t for s in prev.values() for t in s)
    terms = watch_terms()
    compiled = glossary.compile_terms([(n, a, "") for n, a in terms])
    cur_hit, prev_hit = _watch_hits(cur_q, sfr_only, compiled), _watch_hits(prev_q, sfr_only, compiled)
    hit_pids = {pid for h in (cur_hit, prev_hit) for d in h.values() for pid in d}
    info = {p.pk: p for p in Project.objects.filter(pk__in=set(cur) | set(prev) | hit_pids).only("name", "org", "biz_type")}
    names = {pk: p.name for pk, p in info.items()}

    def example(ex_map, t):
        return [{"pid": pid, "project": names.get(pid, ""), "org": info[pid].org if pid in info else "",
                 "biz": (info[pid].biz_type if pid in info else ""), "req": req, "text": text}
                for pid, req, text in ex_map.get(t, [])]

    def row(t):
        n, p = c_cur.get(t, 0), c_prev.get(t, 0)
        share_c, share_p = (n / n_cur if n_cur else 0.0), (p / n_prev if n_prev else 0.0)
        return {"k": t, "cur": n, "prev": p, "share_cur": round(share_c * 100), "share_prev": round(share_p * 100),
                "diff": round((share_c - share_p) * 100), "examples": example(cur_ex if n else prev_ex, t)}

    # 사전 용어를 이루는 낱말은 아래 변화 목록에 또 나오지 않게 뺀다 (업계 동향 용어 칸에서 따로 보여 줌)
    watch_set = set().union(*(tokens(a) for _n, al in terms for a in al + [_n])) if terms else set()
    # 흔한 말 = 등록한 말 + 이전·최근 둘 다 COMMON_SHARE% 이상. 업계 동향 용어는 흔해져도 따로 보여 주므로 제외
    is_common = lambda r: r["k"] not in watch_set and (
        r["k"] in WORDS["common"] or (r["share_prev"] >= COMMON_SHARE and r["share_cur"] >= COMMON_SHARE))
    every = {t: row(t) for t in set(c_cur) | set(c_prev)}
    common = sorted((r for r in every.values() if is_common(r) and (r["cur"] or r["prev"])), key=lambda r: -r["cur"])
    rows = [r for r in every.values() if r["k"] not in watch_set and not is_common(r)]
    cur_rows = [r for r in rows if r["cur"] >= MIN_DOCS]
    new = sorted((r for r in cur_rows if r["prev"] == 0), key=lambda r: -r["cur"])
    up = sorted((r for r in cur_rows if r["prev"] and r["diff"] > 0), key=lambda r: -r["diff"])
    down = sorted((r for r in cur_rows if r["prev"] and r["diff"] < 0), key=lambda r: r["diff"])
    gone = sorted((r for r in rows if r["cur"] == 0 and r["prev"] >= MIN_DOCS and n_prev), key=lambda r: r["diff"])
    def watch_row(name):
        n, p = len(cur_hit[name]), len(prev_hit[name])
        share_c, share_p = (n / n_cur if n_cur else 0.0), (p / n_prev if n_prev else 0.0)
        ex = [{"pid": pid, "project": names.get(pid, ""), "org": info[pid].org if pid in info else "",
               "biz": info[pid].biz_type if pid in info else "", "req": req, "text": text}
              for pid, (req, text) in list((cur_hit if n else prev_hit)[name].items())[:EXAMPLES]]
        return {"k": name, "cur": n, "prev": p, "share_cur": round(share_c * 100), "share_prev": round(share_p * 100),
                "diff": round((share_c - share_p) * 100), "examples": ex}
    watch = [r for r in (watch_row(n) for n, _a in terms) if r["cur"] or r["prev"]]
    watch.sort(key=lambda r: (-(r["cur"] - r["prev"]), -r["cur"], r["k"]))
    steady = common
    groups = {"watch": watch, "new": new, "up": up, "steady": steady, "down": down, "gone": gone}
    basis = lambda ids: [{"pid": i, "name": names.get(i, "")} for i in sorted(ids)]
    return {
        "summary": _headline(groups, n_cur, n_prev, months),
        "req_count": cur_req, "prev_req_count": prev_req,
        "basis": basis(cur), "prev_basis": basis(prev), "sfr_only": sfr_only, "min_docs": MIN_DOCS,
        "months": months, "window": [month_str(cur_b), month_str(month_d)], "prev_window": [month_str(prev_b), month_str(add_months(cur_b, -1))],
        "projects": n_cur, "prev_projects": n_prev, "small": min(n_cur, n_prev) < SMALL_SAMPLE, "small_sample": SMALL_SAMPLE,
        "new": new[:TOP_KEYWORDS], "up": up[:TOP_KEYWORDS], "steady": steady[:TOP_KEYWORDS * 2],
        "down": down[:TOP_KEYWORDS], "gone": gone[:TOP_KEYWORDS], "watch": watch,
        "enough": n_cur >= 2 and n_prev >= 1, "biz": list(biz or []),
    }


FIELD_ORDER = ["ERP", "업무포털", "경영지원", "정보계", "정보시스템 구축·컨설팅", "기타"]
DRAFT = ("ERP", "업무포털", "경영지원")   # 초안을 쓰는 분야 (classify.rules.DRAFT_FIELDS 와 같음)


def field_mix(month_d: date, months: int, maint: bool | None = False) -> list:
    """(예전 리포트 형식) 초안 분야(주 분야)별 사업 수. 새 리포트는 sector_mix 를 쓰고, 이것은 예전 JSON 도넛 확인용으로만 남김"""
    _, _, cur_q, prev_q = _queries(month_d, months, maint)
    cur = Counter((f or "기타") for f in cur_q.values_list("field", flat=True))
    prev = Counter((f or "기타") for f in prev_q.values_list("field", flat=True))
    total = sum(cur.values()) or 1
    names = [f for f in FIELD_ORDER if cur[f] or prev[f]] + sorted(f for f in set(cur) | set(prev) if f not in FIELD_ORDER)
    return [{"field": f, "cur": cur[f], "prev": prev[f], "share": round(cur[f] / total * 100), "diff": cur[f] - prev[f],
             "draft": f in DRAFT} for f in names]


BIZ_ORDER = ["신규 구축", "고도화", "ISP·컨설팅", "감리", "라이선스·임차", "기타"]   # 분야 막대 안 사업유형 (유지보수·인력지원은 이미 뺌)
# dataviz 기본 범주 팔레트 1~5번 (이웃한 색끼리 색각이상 구분 통과) + 기타는 회색
BIZ_COLORS = {"신규 구축": "#257de0", "고도화": "#f47230", "ISP·컨설팅": "#00b894", "감리": "#f2a600",
              "라이선스·임차": "#ee7fac", "기타": "#c6c9d0"}


def sector_mix(month_d: date, months: int) -> list:
    """리포트 분야(sectors.NAMES)별 사업 수와 그 안의 사업유형: 최근 구간 vs 이전 구간. 키워드 비교와 같은 사업을 센다."""
    _, _, cur_q, prev_q = _queries(month_d, months, False)
    count = lambda q: Counter((classify_sector(n, d or o), b if b in BIZ_ORDER else "기타")
                              for n, b, d, o in q.values_list("name", "biz_type", "demand_org", "org"))
    cur, prev = count(cur_q), count(prev_q)
    of = lambda c, s: sum(v for (k, _b), v in c.items() if k == s)
    total = sum(cur.values()) or 1
    rows = []
    for s in SECTOR_NAMES:
        n, p = of(cur, s), of(prev, s)
        if n or p:
            rows.append({"sector": s, "cur": n, "prev": p, "diff": n - p, "share": round(n / total * 100),
                         "hint": SECTOR_HINT.get(s, ""), "biz": [{"biz": b, "n": cur[(s, b)]} for b in BIZ_ORDER if cur[(s, b)]]})
    return rows


def sector_projects(month_d: date, months: int, sector: str, prev: bool = False) -> list[dict]:
    """리포트 분야 하나에 든 사업 (분야 막대와 같은 구간·같은 사업). prev=True 면 앞 구간. 최근 공고 먼저"""
    from django.db.models import Count
    _, _, cur_q, prev_q = _queries(month_d, months, False)
    q = (prev_q if prev else cur_q).annotate(n_req=Count("requirements", distinct=True)).order_by("-first_seen", "-id")
    out = []
    for p in q.only("name", "org", "demand_org", "biz_type", "first_seen", "amount"):
        if classify_sector(p.name, p.demand_org or p.org) != sector:
            continue
        out.append({"pk": p.pk, "name": p.name, "org": p.demand_org or p.org, "biz": p.biz_type if p.biz_type in BIZ_ORDER else "기타",
                    "day": p.first_seen, "amount": p.amount, "n_req": p.n_req})
    return out


# ---------------------------------------------------------------- 요구사항 묶음 (T-11)

# 분류 순서: 기능 먼저, 그다음 AI·보안 사업에서 바뀌는 비기능. 안전(SAR)은 거의 없어 뺌
BUNDLE_CATS = [("SFR", "기능"), ("SER", "보안"), ("QUR", "품질"), ("PER", "성능"), ("DAR", "데이터"), ("SIR", "인터페이스"),
               ("TER", "테스트"), ("ECR", "장비 구성"), ("COR", "제약사항"), ("PMR", "프로젝트 관리"), ("PSR", "프로젝트 지원")]
BUNDLE_MIN_ORGS = 4      # 최근 구간에 이만큼 이상의 기관이 넣은 묶음만 (한 기관이 해마다 낸 비슷한 사업을 여러 번 세지 않게 기관으로 셈)
BUNDLE_RISE = 1.5        # 늘어남 = 비중이 직전의 이 배 이상이고
BUNDLE_GAP = 2           # 이 %p 이상 오름 (상투 요구사항의 작은 흔들림은 빼려고)
BUNDLE_TOP = 8           # 분류마다 '많이 넣는'·'늘어난' 묶음 수
BUNDLE_EX = 3            # 묶음마다 실제 요구사항 예시 수 (기관이 겹치지 않게)
_GENERIC = re.compile(r"요구사항|일반|공통|사항|기타|시스템|기능")   # 이것만 남는 이름('기타', '시스템 공통 요구사항')은 내용이 없어 뺌


_CORE_DROP = re.compile(r"관리|기능|시스템|요구사항")   # 묶음 이름 비교에서 빼는 흔한 말 (핵심어끼리도 겹쳐야 같은 묶음)


def _near(top_n: str, n: str) -> bool:
    """정규화한 이름 n 이 묶음 대표(가장 많이 쓴 이름) top_n 과 같은 요구사항인가.
    gaps.similarity 만으로는 짧은 'X관리'가 '?관'+'관리' 두 글자쌍만 겹쳐도 0.6 이 됨
    ('근태관리' ↔ '로그 수집 및 수집상태 관리', '세무관리' ↔ '임직원 업무 관리', '자금관리' ↔ '퇴직금관리') →
    흔한 말을 뺀 핵심어('근태')가 서로 들어 있거나 핵심어끼리도 비슷해야 함. 마법사(gaps)는 그대로"""
    from . import gaps
    if gaps.similarity(n, top_n) < gaps.SAME:
        return False
    a, b = _CORE_DROP.sub("", top_n), _CORE_DROP.sub("", n)
    if len(a) < 2:          # 대표가 흔한 말뿐('시스템 관리')이면 원래 기준만
        return True
    if len(b) < 2:
        return False
    return a in b or b in a or gaps.similarity(a, b) >= gaps.SAME


SKEW_SHARE = 0.7          # 묶음을 넣은 기관의 이만큼 이상이 한 분야이고
SKEW_LIFT = 2             # 그 분야가 전체 기관에서 차지하는 비율의 이 배 이상이면 '○○ 위주' (ERP 사업의 근태·자금·세무 같은 것)
SECTOR_MIN_ORGS = 3       # 분야별 묶음: 그 분야에서 이만큼 이상의 기관이 넣은 묶음만 (분야는 기관이 적어 전체 기준 4 보다 낮춤)
SECTOR_SMALL = 20         # 분야 기관이 이보다 적으면 '추세 참고용'
SECTOR_TOP = 10           # 분야별 '많이 넣는'·'늘어난' 묶음 수


def _pick(xs: list, min_orgs: int, top: int) -> tuple[list, list, list]:
    """묶음 행들 → (많이 넣는, 늘어난, 줄어든). 늘어남 = 비중이 직전의 BUNDLE_RISE 배 이상·BUNDLE_GAP %p 이상"""
    common = sorted((x for x in xs if x["orgs"] >= min_orgs), key=lambda x: (-x["orgs"], -x["cur"], x["k"]))[:top]
    rising = sorted((x for x in xs if x["orgs"] >= min_orgs and x["diff"] >= BUNDLE_GAP
                     and x["share_cur"] >= x["share_prev"] * BUNDLE_RISE), key=lambda x: (-x["diff"], x["k"]))[:top]
    falling = sorted((x for x in xs if x["prev_orgs"] >= min_orgs and x["diff"] <= -BUNDLE_GAP
                      and x["share_cur"] * BUNDLE_RISE <= x["share_prev"]), key=lambda x: (x["diff"], x["k"]))[:max(1, top // 2)]
    return common, rising, falling


def bundles(month_d: date, months: int, biz: tuple | None = BUILD) -> dict:
    """요구사항 이름을 비슷한 것끼리 묶어(gaps.cluster_rows, 글자 두 개씩 겹침 — 마법사 '빠진 요구사항 점검'과 같은 방법)
    분류(기능·보안·품질·성능 …)마다 많이 넣는 묶음·늘어난 묶음·줄어든 묶음. 두 구간을 한꺼번에 묶어 같은 묶음끼리 비교한다.
    비중 = 그 묶음을 넣은 기관 ÷ 구간 기관 (사업으로 나누면 같은 기관의 비슷한 사업, 지난 문서 채우기로 늘어난 직전 구간 사업 수에 흔들림).
    묶음 이름 = 가장 많이 쓴 이름.
    분야(2026-12-18): 같은 묶음을 리포트 분야(classify_sector)마다 다시 세어 by_sector(분모 = 그 분야 기관)를 만들고,
    넣은 기관이 한 분야에 몰린 묶음에는 sector('행정·경영지원' 등)를 붙임 — ERP 사업 몇 건의 근태·자금·세무가 전체 '늘어난 묶음'을 채우던 것"""
    from . import gaps
    from .store import normalize_org
    _, _, cur_q, prev_q = _queries(month_d, months, False, biz)
    cur, prev = set(cur_q.values_list("pk", flat=True)), set(prev_q.values_list("pk", flat=True))
    if not cur or not prev:
        return {}
    info = {p.pk: p for p in Project.objects.filter(pk__in=cur | prev).only("name", "org", "demand_org")}
    org = {pk: normalize_org(p.demand_org or p.org) or str(pk) for pk, p in info.items()}
    sec = {pk: classify_sector(p.name, p.demand_org or p.org) for pk, p in info.items()}
    rows = list(Requirement.objects.filter(project_id__in=cur | prev).exclude(name="").order_by("id")
                .values("id", "project_id", "name", "category", "req_id", "definition", "detail"))
    by_id = {r["id"]: r for r in rows}
    n_cur, n_prev = len({org[x] for x in cur}), len({org[x] for x in prev})   # 비중의 분모 = 구간 기관 수
    # 분야별 분모: (분야, 기관) 쌍 — 한 기관이 두 분야 사업을 냈으면 두 분야에 다 셈
    sec_cur = Counter(s for s, _o in {(sec[x], org[x]) for x in cur})
    sec_prev = Counter(s for s, _o in {(sec[x], org[x]) for x in prev})

    def examples(core, only=None):
        ex, seen = [], set()
        for r in sorted(core, key=lambda r: (r["project_id"] not in cur, r["name"].strip() != top, not r["detail"], r["id"])):
            o = org[r["project_id"]]
            if o in seen or (only and sec[r["project_id"]] != only):
                continue
            seen.add(o)
            p = info[r["project_id"]]
            ex.append({"pid": p.pk, "project": p.name, "org": p.demand_org or p.org, "req": r["name"].strip(),
                       "text": _excerpt(r["detail"] or r["definition"])})
            if len(ex) >= BUNDLE_EX:
                break
        return ex

    out, per_sec = defaultdict(list), defaultdict(list)
    for c in gaps.cluster_rows(rows):
        if len(c["projects"]) < BUNDLE_MIN_ORGS:
            continue
        # 묶음은 대표(처음 나온 이름)와 비슷하면 들어가므로 이름이 사슬처럼 번질 수 있음 → 가장 많이 쓴 이름과 비슷한 요구사항만 셈
        top = max(c["names"], key=lambda k: (c["names"][k], -len(k), k))
        top_n = gaps.normalize(top)
        if not _GENERIC.sub("", top_n):
            continue
        near = {n for n in c["names"] if _near(top_n, gaps.normalize(n))}
        core = [by_id[i] for i in c["members"] if by_id[i]["name"].strip() in near]
        pc = {r["project_id"] for r in core} & cur
        pp = {r["project_id"] for r in core} & prev
        oc, op = {org[x] for x in pc}, {org[x] for x in pp}
        cats = Counter(category_of(Requirement(category=r["category"], req_id=r["req_id"])) for r in core)
        cat = max(cats, key=lambda k: (cats[k], k))
        label = dict(BUNDLE_CATS).get(cat, cat)
        alias = [n for n in sorted(near, key=lambda k: (-c["names"][k], len(k))) if n != top and len(n) <= 40][:3]
        sc_pairs = Counter(s for s, _o in {(sec[x], org[x]) for x in pc})
        sp_pairs = Counter(s for s, _o in {(sec[x], org[x]) for x in pp})
        # 분야별로 다시 셈 (분모 = 그 분야 기관)
        for s in set(sc_pairs) | set(sp_pairs):
            a, b = sc_pairs[s], sp_pairs[s]
            if (a < SECTOR_MIN_ORGS and b < SECTOR_MIN_ORGS) or not sec_cur[s] or not sec_prev[s]:
                continue
            x, y = a / sec_cur[s] * 100, b / sec_prev[s] * 100
            per_sec[s].append({"k": top, "alias": alias, "cat": cat, "label": label, "orgs": a, "prev_orgs": b,
                               "cur": len({p for p in pc if sec[p] == s}), "prev": len({p for p in pp if sec[p] == s}),
                               "share_cur": round(x, 1), "share_prev": round(y, 1), "diff": round(x - y, 1),
                               "examples": examples(core, s)})
        if len(oc) < BUNDLE_MIN_ORGS and len(op) < BUNDLE_MIN_ORGS:
            continue
        # 한 분야 위주인가: 넣은 기관(최근, 없으면 직전) 중 가장 많은 분야의 몫이 SKEW_SHARE 이상이고 그 분야 기본 몫의 SKEW_LIFT 배 이상
        pairs, den, base = (sc_pairs, len(oc), sec_cur) if oc else (sp_pairs, len(op), sec_prev)
        skew = ""
        if pairs:
            s, n = max(pairs.items(), key=lambda kv: (kv[1], kv[0]))
            share, base_share = n / den, base[s] / (sum(base.values()) or 1)
            if s != "기타" and share >= SKEW_SHARE and share >= base_share * SKEW_LIFT:
                skew = s
        sc, sp = len(oc) / n_cur * 100, len(op) / n_prev * 100
        out[cat].append({"k": top, "alias": alias, "orgs": len(oc), "prev_orgs": len(op), "cur": len(pc), "prev": len(pp),
                         "share_cur": round(sc, 1), "share_prev": round(sp, 1), "diff": round(sc - sp, 1),
                         "sector": skew, "examples": examples(core)})
    groups = []
    for cat, label in BUNDLE_CATS:
        common, rising, falling = _pick(out.get(cat, []), BUNDLE_MIN_ORGS, BUNDLE_TOP)
        if common or rising or falling:
            groups.append({"cat": cat, "label": label, "common": common, "rising": rising, "falling": falling})
    by_sector = {}
    for s in SECTOR_NAMES:
        if not per_sec.get(s):
            continue
        common, rising, falling = _pick(per_sec[s], SECTOR_MIN_ORGS, SECTOR_TOP)
        by_sector[s] = {"orgs": sec_cur[s], "prev_orgs": sec_prev[s], "small": min(sec_cur[s], sec_prev[s]) < SECTOR_SMALL,
                        "common": common, "rising": rising, "falling": falling}
    return {"months": months, "projects": len(cur), "prev_projects": len(prev), "biz": list(biz or []),
            "orgs": n_cur, "prev_orgs": n_prev,
            "min_orgs": BUNDLE_MIN_ORGS, "rise": BUNDLE_RISE, "gap": BUNDLE_GAP, "groups": groups,
            "sector_min_orgs": SECTOR_MIN_ORGS, "sector_small": SECTOR_SMALL, "by_sector": by_sector}


RISING_BARS = 12   # 2부 '요구사항 묶음 비중 변화' 그림의 늘어난 묶음 행 수
FALLING_BARS = 6   # 같은 그림의 줄어든 묶음 행 수
MOST_BUNDLES = 10  # 2부 '많이 넣는 기능 요구사항' 그림의 행 수


def _flat(b: dict, key: str) -> list:
    return [{**x, "label": g["label"], "cat": g["cat"]} for g in b.get("groups", []) for x in g[key]]


def bundle_view(b: dict) -> dict:
    """2부 그림용 (2026-12-18 부터 낱말 키워드 그림 대신):
    rows = 모든 분류의 늘어난 묶음(오름 폭 순 RISING_BARS 개), falling = 줄어든 묶음(내림 폭 순 FALLING_BARS 개) — 같은 눈금,
    most = 기능 묶음 중 넣은 기관이 많은 것(MOST_BUNDLES 개, 1등 = 100%). 비기능 '많이 넣는' 묶음은 착수보고·하자보수 같은 상투 과업이 대부분이라 자세히 보기에만"""
    rows = sorted(_flat(b, "rising"), key=lambda x: (-x["diff"], x["k"]))[:RISING_BARS]
    falling = sorted(_flat(b, "falling"), key=lambda x: (x["diff"], x["k"]))[:FALLING_BARS]
    top = max([max(r["share_cur"], r["share_prev"]) for r in rows + falling] + [1])
    bar = lambda r: dict(r, w_cur=round(r["share_cur"] / top * 100), w_prev=round(r["share_prev"] / top * 100))
    most = sorted((x for x in _flat(b, "common") if x["cat"] == "SFR"), key=lambda x: (-x["share_cur"], -x["orgs"], x["k"]))[:MOST_BUNDLES]
    m_top = max([r["share_cur"] for r in most] + [1])
    nonfunc = sum(len(g["rising"]) for g in b.get("groups", []) if g["cat"] != "SFR")
    return {"rows": [bar(r) for r in rows], "falling": [bar(r) for r in falling],
            "most": [dict(r, w=round(r["share_cur"] / m_top * 100)) for r in most],
            "n_rising": sum(len(g["rising"]) for g in b.get("groups", [])), "n_nonfunc": nonfunc,
            "n_falling": sum(len(g["falling"]) for g in b.get("groups", [])), "skew_pct": round(SKEW_SHARE * 100)}


# ---------------------------------------------------------------- 사업 금액 · 평가 비율 (T-10)

MIN_AMOUNT = 1_000_000          # 이보다 적은 금액(1원 같은 잘못 적은 값)은 금액 통계에서 뺌
BUDGET_BIZ = [b for b in BIZ_ORDER if b != "기타"]   # 금액 그림의 사업유형 행 (기타는 표에만)
RATIOS = ("90:10", "80:20")     # 기술:가격 비율 칸 (나머지는 '기타')


def _quart(xs: list) -> dict:
    """금액 목록 → 중앙값·1사분위·3사분위 (원). 하나뿐이면 셋 다 그 값"""
    import statistics
    xs = sorted(xs)
    if not xs:
        return {"med": None, "q1": None, "q3": None}
    if len(xs) == 1:
        return {"med": xs[0], "q1": xs[0], "q3": xs[0]}
    q1, med, q3 = statistics.quantiles(xs, n=4, method="inclusive")
    return {"med": round(med), "q1": round(q1), "q3": round(q3)}


def _budget_rows(q) -> list[dict]:
    """[(분야, 사업유형, 금액 또는 None, 사업 pk)] — 동향 범위(유지보수·인력지원, 뺀 분야 제외)"""
    out = []
    for pk, name, b, d, o, amt in q.values_list("pk", "name", "biz_type", "demand_org", "org", "amount"):
        sec = classify_sector(name, d or o)
        if sec in SECTOR_EXCLUDE:
            continue
        out.append((sec, b if b in BIZ_ORDER else "기타", amt if amt and amt >= MIN_AMOUNT else None, pk))
    return out


def _bid_terms(pks) -> dict:
    """사업 pk → (기술:가격 비율, 계약방법). 본공고 중 값이 있는 가장 최근 것 (사전규격에는 없음)"""
    ratio, method = {}, {}
    for pid, tech, price, m in (Notice.objects.filter(project_id__in=pks, source="g2b_bid")
                                .order_by("posted", "pk").values_list("project_id", "tech_ratio", "price_ratio", "contract_method")):
        if tech and price:
            ratio[pid] = f"{tech}:{price}"
        if m:
            method[pid] = m
    return {pk: (ratio.get(pk), method.get(pk)) for pk in pks}


def budget_mix(month_d: date, months: int) -> dict:
    """분야·사업유형별 사업 금액(중앙값·사분위)과 기술:가격 평가 비율·계약방법. 요구사항을 읽었는지와 상관없이
    그 구간에 공고된 동향 범위 사업 전부 (금액은 요구사항이 없어도 공고에 있으므로 표본이 훨씬 큼).
    금액 = 공고의 추정가격(없으면 배정예산, store.py), VAT 제외 여부는 공고마다 다를 수 있음"""
    cur_b, prev_b = add_months(month_d, -(months - 1)), add_months(month_d, -(2 * months - 1))
    base = Project.objects.exclude(biz_type__in=APART)
    cur = _budget_rows(base.filter(first_seen__gte=cur_b, first_seen__lt=add_months(month_d, 1)))
    prev = _budget_rows(base.filter(first_seen__gte=prev_b, first_seen__lt=cur_b))
    terms = _bid_terms([r[3] for r in cur])

    def group(rows, prev_rows=()):
        amts = [a for _s, _b, a, _p in rows if a]
        ratio = Counter((terms[p][0] if terms[p][0] in RATIOS else ("기타" if terms[p][0] else "")) for *_x, p in rows)
        method = Counter(terms[p][1] or "" for *_x, p in rows)
        prev_amts = [a for _s, _b, a, _p in prev_rows if a]
        return {"n": len(rows), "n_amt": len(amts), **_quart(amts), "prev_n": len(prev_rows),
                "prev_med": _quart(prev_amts)["med"],
                "ratio": {k: ratio[k] for k in (*RATIOS, "기타") if ratio[k]}, "ratio_n": sum(v for k, v in ratio.items() if k),
                "method": dict(Counter({k: v for k, v in method.items() if k}).most_common(4))}

    by_biz = [dict(group([r for r in cur if r[1] == b], [r for r in prev if r[1] == b]), biz=b)
              for b in BIZ_ORDER if any(r[1] == b for r in cur)]
    by_sector = []
    for s in SECTOR_NAMES:
        rows = [r for r in cur if r[0] == s]
        if rows:
            by_sector.append({"sector": s, **group(rows, [r for r in prev if r[0] == s]),
                              "biz": [dict(group([r for r in rows if r[1] == b]), biz=b) for b in BIZ_ORDER if any(r[1] == b for r in rows)]})
    return {"months": months, "window": [month_str(cur_b), month_str(month_d)], "min_amount": MIN_AMOUNT,
            "total": dict(group(cur, prev), biz="전체"), "biz": by_biz, "sectors": by_sector}


PRESPEC_SRC = ("g2b_prespec", "korail_prespec")
BID_SRC = ("g2b_bid", "korail_bid")
PRESPEC_ROWS = 15      # 표에 보일 사업 수 (금액 큰 순)
PRESPEC_TERMS = 15


def prespec(month_d: date, today: date | None = None) -> dict:
    """T-5 본공고 전 사업: 그 달에 사전규격이 나왔고 기준일(진행 중이면 오늘, 아니면 그 달 말일)까지 입찰공고가 없는 사업.
    2부와 같은 범위(신규 구축·고도화, 동향 제외 분야 뺌). 사전규격 → 입찰공고는 보통 1~2주(중앙값 8일)라 '곧 나올 제안요청서'.
    끝내 입찰공고가 안 나오는 것(취소·수의계약 등)도 섞임. 요구사항은 사전규격 문서를 받은 사업만 있음.
    terms: 업계 동향 용어가 사업명·요구사항에 나온 사업 수 ('곧 RFP 에 나올 말')"""
    end = add_months(month_d, 1)
    cut = min(today or date.today(), end - timedelta(days=1))
    first = {}
    for pid, day in Notice.objects.filter(source__in=PRESPEC_SRC, posted__gte=month_d, posted__lte=cut,
                                          project__isnull=False).values_list("project_id", "posted"):
        first[pid] = min(day, first.get(pid, day))
    bid = set(Notice.objects.filter(project_id__in=list(first), source__in=BID_SRC, posted__lte=cut)
              .values_list("project_id", flat=True))
    qs = Project.objects.filter(pk__in=[p for p in first if p not in bid], biz_type__in=BUILD)
    qs = qs.exclude(pk__in=_out_of_scope(qs)).annotate(n_req=Count("requirements"))
    projects = list(qs.only("name", "org", "demand_org", "amount", "biz_type"))
    compiled = glossary.compile_terms([(n, a, "") for n, a in watch_terms()])
    hits = _watch_hits([p.pk for p in projects], False, compiled)
    for p in projects:                                         # 요구사항이 없어도 사업명에 나오면 셈
        for name, _c, rx in compiled:
            if p.pk not in hits[name] and rx.search(p.name or ""):
                hits[name][p.pk] = ("", "")
    by_term = defaultdict(list)
    for name, got in hits.items():
        for pid in got:
            by_term[pid].append(name)
    rows = [{"name": p.name, "org": p.demand_org or p.org, "amount": p.amount, "biz": p.biz_type,
             "sector": classify_sector(p.name, p.demand_org or p.org), "day": first[p.pk].isoformat(),
             "n_req": p.n_req, "terms": sorted(by_term[p.pk])} for p in projects]
    rows.sort(key=lambda r: (-(r["amount"] or 0), r["day"]))
    names = {p.pk: p.name for p in projects}
    terms = sorted(({"k": k, "n": len(v), "projects": [names[i] for i in list(v)[:5]]} for k, v in hits.items() if v),
                   key=lambda t: (-t["n"], t["k"]))
    return {"as_of": cut.isoformat(), "n": len(rows), "with_req": sum(1 for r in rows if r["n_req"]),
            "amount": sum(r["amount"] or 0 for r in rows), "sectors": Counter(r["sector"] for r in rows).most_common(),
            "biz": Counter(r["biz"] for r in rows).most_common(), "rows": rows[:PRESPEC_ROWS],
            "terms": terms[:PRESPEC_TERMS]}


def won(x) -> str:
    """원 → '3.2억', '4,500만' (화면용)"""
    if x is None:
        return "-"
    if x >= 100_000_000:
        v = x / 100_000_000
        return (f"{v:,.0f}" if v >= 100 else f"{v:.1f}".rstrip("0").rstrip(".")) + "억"
    return f"{round(x / 10_000):,}만"


def budget_view(b: dict) -> dict:
    """금액 범위 그림(로그 눈금)·평가 비율 막대용 값. 화면은 이 값만 읽음"""
    import math
    rows = [r for r in b.get("biz", []) if r["biz"] in BUDGET_BIZ and r["med"]]
    if not rows:
        return {}
    lo = math.floor(math.log10(min(r["q1"] for r in rows)))
    hi = math.ceil(math.log10(max(r["q3"] for r in rows)))
    hi = max(hi, lo + 1)
    pos = lambda x: round((math.log10(x) - lo) / (hi - lo) * 100, 2)
    ticks = [{"at": pos(10 ** e), "label": won(10 ** e)} for e in range(lo, hi + 1)]
    out = []
    for r in rows:
        rt = r["ratio_n"] or 1
        out.append(dict(r, x1=pos(r["q1"]), x3=pos(r["q3"]), xm=pos(r["med"]), w=max(pos(r["q3"]) - pos(r["q1"]), 0.6),
                        med_s=won(r["med"]), q1_s=won(r["q1"]), q3_s=won(r["q3"]), prev_s=won(r["prev_med"]),
                        diff=(None if not r["prev_med"] else round((r["med"] - r["prev_med"]) / r["prev_med"] * 100)),
                        ratio_bars=[{"k": k, "n": r["ratio"].get(k, 0), "w": round(r["ratio"].get(k, 0) / rt * 100, 1),
                                     "cls": ("r1" if k == RATIOS[0] else "r2" if k == RATIOS[1] else "r3")}
                                    for k in (*RATIOS, "기타") if r["ratio"].get(k)],
                        ratio_pct=round(r["ratio_n"] / r["n"] * 100) if r["n"] else 0))
    sectors = [dict(s, med_s=won(s["med"]), q1_s=won(s["q1"]), q3_s=won(s["q3"]),
                    biz={x["biz"]: dict(x, med_s=won(x["med"])) for x in s["biz"]}) for s in b.get("sectors", [])]
    t = b["total"]
    return {"rows": out, "ticks": ticks, "sectors": sectors, "cols": [r["biz"] for r in b.get("biz", [])],
            "total": dict(t, med_s=won(t["med"]), prev_s=won(t["prev_med"])), "months": b["months"], "window": b["window"],
            "min_s": won(b["min_amount"])}


def build(month: str, months: int | None = None, today: date | None = None) -> dict:
    """한 달 치 리포트 내용(JSON 으로 저장할 사전). as_of = 만든 날 (그 달이 끝나기 전에 만든 것이면 ensure_monthly 가 다시 만듦)"""
    d = month_start(month)
    # 기능 요구사항(SFR)만: RFP 에 넣을 기능을 고를 때 보는 목록. 신규 구축·고도화만 (T-8: ISP·감리가 섞이면 '감리·목표'가 늘어 보임)
    kw = keyword_change(d, sfr_only=True, months=months, maint=False, biz=BUILD)
    from . import newstrend, policy
    return {
        "month": month, "as_of": (today or date.today()).isoformat(),
        "scope": "정보화사업 (요구사항을 읽어 둔 사업 · 유지보수·인력지원 사업과 교육·학사·공간정보·안전·재난 분야 제외)",
        "news": newstrend.cloud(d),                                                   # 1부: 그 달 IT 뉴스 워드클라우드
        "policy": policy.month(d),                                                    # 1부: 제도·지침 변화 (T-12)
        "keywords": kw,
        "keywords_all": keyword_change(d, months=kw["months"], maint=False, biz=BUILD),   # 모든 분류(보안·성능·테스트 포함)
        # ISP·컨설팅, 감리는 따로 (요구사항 대부분이 기능 아닌 과업이라 모든 분류로). 구간은 유형마다 표본에 맞게
        "by_biz": {b: keyword_change(d, months=months, maint=False, biz=(b,)) for b in OTHER_BIZ},
        "sectors": sector_mix(d, kw["months"]),                                       # 분야별·사업유형별 사업 수 (모든 사업유형, 키워드 비교와 같은 구간)
        "bundles": bundles(d, kw["months"]),                                         # 요구사항 묶음 — 기능·비기능 분류별 (T-11)
        "budget": budget_mix(d, kw["months"]),                                        # 사업 금액·평가 비율 (요구사항 유무와 상관없이 공고 전부, T-10)
        "prespec": prespec(d, today),                                                 # 본공고 전 사업(사전규격만 나온 사업, T-5)
    }


def generate(month: str, user=None, auto: bool = False, today: date | None = None) -> Report:
    """리포트를 만들어 저장 (같은 달이 이미 있으면 새로 계산해 덮어씀)"""
    data = build(month, today=today)
    obj, _ = Report.objects.update_or_create(
        month=month, defaults={"data": data, "generated_by": user, "auto": auto})
    return obj


def add_ai(obj: Report, model: str | None = None) -> bool:
    """로컬 AI 해설을 리포트에 붙여 저장 (data["ai"]). Ollama 가 꺼져 있거나 쓸 내용이 없으면 False.
    계산은 위에서 끝났고 AI 는 저장된 숫자를 문장으로 풀어 쓰기만 함 (llm.report_ai)"""
    from . import llm
    if not llm.available():
        return False
    ai = llm.report_ai(obj.data, model)
    if not ai or not ai.get("summary"):
        return False
    obj.data = {**obj.data, "ai": ai}
    obj.save(update_fields=["data"])
    return True


def add_policy(obj: Report) -> Report:
    """저장된 리포트에 제도·지침 변화(data["policy"])만 새로 계산해 붙임 (다른 칸·AI 해설은 그대로, 몇 초)"""
    from . import policy
    obj.data = {**obj.data, "policy": policy.month(month_start(obj.month))}
    obj.save(update_fields=["data"])
    return obj


def add_prespec(obj: Report) -> Report:
    """저장된 리포트에 본공고 전 사업(data["prespec"])만 새로 계산해 붙임 (기준일 = 리포트 기준일, 다른 칸·AI 해설은 그대로)"""
    obj.data = {**obj.data, "prespec": prespec(month_start(obj.month), as_of(obj))}
    obj.save(update_fields=["data"])
    return obj


def previous_month(today: date | None = None) -> str:
    return month_str(add_months((today or date.today()).replace(day=1), -1))


def as_of(obj: Report) -> date:
    """리포트 자료 기준일 = 만든 날 (예전 리포트는 as_of 가 없어 생성 시각)"""
    a = (obj.data or {}).get("as_of")
    return date.fromisoformat(a) if a else timezone.localdate(obj.generated)


def made_before_month_end(obj: Report) -> bool:
    """그 달이 끝나기 전에 만든 리포트인가 (월중에 '이번 달까지' 보려고 만든 것 → 화면에 '진행 중', 달이 끝나면 ensure_monthly 가 다시 만듦)"""
    return as_of(obj) < add_months(month_start(obj.month), 1)


def in_progress_months() -> set:
    """진행 중(그 달이 끝나기 전에 만든) 리포트의 월 — 대상 월 고르기 목록에 표시"""
    out = set()
    for month, a, gen in Report.objects.values_list("month", "data__as_of", "generated"):
        made = date.fromisoformat(a) if a else timezone.localdate(gen)
        if made < add_months(month_start(month), 1):
            out.add(month)
    return out


def ensure_monthly(today: date | None = None) -> Report | None:
    """지난달 리포트가 아직 없거나 그 달 중간에 만든 것이면 (다시) 만든다
    (매일 수집이 끝난 뒤 호출 → 매월 첫 실행에서 한 번만 만들어짐)"""
    m = previous_month(today)
    old = Report.objects.filter(month=m).first()
    if old and not made_before_month_end(old):
        return None
    obj = generate(m, auto=True, today=today)
    try:  # AI 해설은 덤: 실패해도 리포트는 그대로 둠
        add_ai(obj)
    except Exception:
        pass
    return obj


def refresh_current(today: date | None = None) -> Report | None:
    """이번 달 리포트가 이미 있으면 오늘 자료로 다시 계산 (T-6, 사용자 결정 2026-12-18: 숫자만 매일, 없으면 만들지 않음).
    AI 해설은 빠짐(옛 해설이 새 숫자와 어긋나므로) → 달이 끝난 뒤 ensure_monthly 가 한 달 치로 다시 만들 때 붙임"""
    today = today or date.today()
    obj = Report.objects.filter(month=month_str(today.replace(day=1))).first()
    if obj is None or as_of(obj) >= today:
        return None
    return generate(obj.month, auto=True, today=today)


def _pct(cur: int, prev: int):
    """이전 구간 대비 증감률(%). 이전이 0 이면 None"""
    return round((cur - prev) / prev * 100, 1) if prev else None


DONUT_COLORS = {"ERP": "#2e4a8f", "업무포털": "#1b9ad6", "경영지원": "#5fb3a8", "정보계": "#8a9bc7",
                "정보시스템 구축·컨설팅": "#c4c9e4", "기타": "#aeb4c0"}


def donut_css(fields: list) -> str:
    """도넛 차트용 conic-gradient 값 (분야 순서대로 현재 구간 사업 수 비율)"""
    total = sum(f["cur"] for f in fields)
    if not total:
        return ""
    parts, at = [], 0.0
    for f in fields:
        if not f["cur"]:
            continue
        end = at + f["cur"] / total * 100
        parts.append(f"{DONUT_COLORS.get(f['field'], '#aeb4c0')} {at:.2f}% {end:.2f}%")
        at = end
    return "conic-gradient(" + ", ".join(parts) + ")"


MOST = 10
WATCH_BARS = 10   # 한 장 요약 '업계 동향 용어' 막대 수


def most_used(k: dict) -> list:
    """최근 구간에 가장 많은 사업이 요구사항에 넣은 말 (늘 쓰는 말·늘어난 말·새로 나온 말에서, 사업 비중 순).
    '연계·분석·관리자'처럼 등록부 [common] 에 올린 상투어는 뺀다. 말마다 실제 요구사항 이름 예시 하나. 막대 길이는 1등 = 100%"""
    pool = {r["k"]: r for g in ("steady", "up", "new") for r in k.get(g, []) if r["k"] not in WORDS["common"]}
    rows = sorted(pool.values(), key=lambda r: (-r["share_cur"], -r["cur"], r["k"]))[:MOST]
    top = max([r["share_cur"] for r in rows] + [1])
    return [{"k": r["k"], "cur": r["cur"], "share": r["share_cur"], "w": round(r["share_cur"] / top * 100),
             "diff": r["share_cur"] - r["share_prev"],
             "ex": next((e["req"] for e in r.get("examples", []) if e.get("req")), "")} for r in rows]


def sector_bars(sectors: list) -> tuple[list, list]:
    """분야 막대(가장 많은 분야 = 100%)와 그 안 사업유형 조각(막대 안 비율), 쓰인 사업유형 범례"""
    top = max([r["cur"] for r in sectors] + [1])
    used = {b["biz"] for r in sectors for b in r["biz"]}
    rows = [dict(r, w=round(r["cur"] / top * 100),
                 biz=[dict(b, w=round(b["n"] / r["cur"] * 100, 2), color=BIZ_COLORS.get(b["biz"], BIZ_COLORS["기타"])) for b in r["biz"]])
            for r in sectors]
    return rows, [{"biz": b, "color": BIZ_COLORS[b]} for b in BIZ_ORDER if b in used]


def overview(k: dict, fields: list | None = None, sectors: list | None = None) -> dict:
    """한 장 요약용 값. k = build()["keywords"]. 화면은 이 값만 읽는다(계산은 여기서)."""
    gap = lambda r: r["share_cur"] - r["share_prev"]
    rising = sorted(k.get("new", []) + k.get("up", []), key=lambda r: (-gap(r), -r["cur"], r["k"]))[:5]
    falling = sorted(k.get("down", []), key=lambda r: (gap(r), r["k"]))[:5]
    top = max([max(r["share_prev"], r["share_cur"]) for r in rising + falling] + [1])   # 막대 길이 기준(가장 큰 비중 = 100%)
    bar = lambda r: {"k": r["k"], "prev": r["prev"], "cur": r["cur"], "share_prev": r["share_prev"], "share_cur": r["share_cur"],
                     "w_prev": round(r["share_prev"] / top * 100), "w_cur": round(r["share_cur"] / top * 100), "diff": gap(r)}
    watch = [r for r in k.get("watch", []) if r["cur"] or r["prev"]][:WATCH_BARS]
    w_top = max([max(r["cur"], r["prev"]) for r in watch] + [1])
    watch = [dict(r, w_cur=round(r["cur"] / w_top * 100), w_prev=round(r["prev"] / w_top * 100)) for r in watch]
    new, gone = k.get("new", [])[:8], k.get("gone", [])[:8]
    n_top = max([r["cur"] for r in new] + [r["prev"] for r in gone] + [1])   # 두 막대 묶음을 같은 눈금으로
    new = [dict(r, w=round(r["cur"] / n_top * 100)) for r in new]
    gone = [dict(r, w=round(r["prev"] / n_top * 100)) for r in gone]
    return {
        "projects": k.get("projects", 0), "projects_pct": _pct(k.get("projects", 0), k.get("prev_projects", 0)),
        "req_count": k.get("req_count", 0), "req_pct": _pct(k.get("req_count", 0), k.get("prev_req_count", 0)),
        "months": k.get("months"), "biz": "·".join(k.get("biz") or []), "rising": [bar(r) for r in rising], "falling": [bar(r) for r in falling],
        "watch": watch,
        "most": most_used(k),
        "new": new, "gone": gone,
        "lines": (k.get("summary") or [])[:2],
        "fields": [dict(f, color=DONUT_COLORS.get(f["field"], "#aeb4c0")) for f in (fields or [])],
        "donut": donut_css(fields or []), "fields_total": sum(f["cur"] for f in (fields or [])),
        # 새 리포트는 sectors(분야 > 사업유형 막대), 예전에 저장한 리포트는 fields(초안 분야 도넛)
        "sectors": sector_bars(sectors)[0] if sectors else [], "biz_legend": sector_bars(sectors)[1] if sectors else [],
        "sectors_total": sum(r["cur"] for r in (sectors or [])),
    }
