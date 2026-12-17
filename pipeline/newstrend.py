"""IT 산업 동향 키워드 (리포트 1부): 저장한 IT 뉴스 기사(NewsArticle)에서 업계 동향 용어가 나온 기사 수를 센다.

- 리포트 1부 워드클라우드(cloud): 그 달 기사에서 용어마다 나온 기사 수 · 지난달과 비교 · 설명 · 대표 기사
- 용어 화면(term_page): 설명 · 월별 기사 수 · 기사 목록 · 관련 유관기관 보고서 · 그 말이 나온 제안요청서·사업명
유관기관 보고서(OrgReport, ITFIND RSS)는 용어마다 '관련 보고서'로 붙이기만 하고 기사 수·증감·용어 뽑기에는 넣지 않는다
(요약이 길고 용어가 많아 섞으면 워드클라우드가 흔들림).
용어 = 관리 화면의 업계 동향 용어 중 '제외'하지 않은 것(잡음 꼴 '통해 AI' 등은 뺌). 별칭으로도 찾는다.
한 기사에 여러 번 나와도 1건. 기사 = 제목 + 요약(Google 뉴스로 모은 기사는 제목만).
워드클라우드·용어 화면 기사 수에서는 그 용어를 검색어로 모은 기사는 세지 않는다 (승인한 용어만 따로 검색하므로 공평하게).
늘었나·줄었나(trend)는 두 달 모두 같은 방식으로 모은 기사 — Google 뉴스 기본 검색어(articles.SEEDS)로 모은 기사 — 안의 비중으로 본다.
매체 RSS 는 2026-12-15 부터 모았고 지난 기사는 Google 뉴스로만 채웠기 때문 (전체 기사 수로 비교하면 RSS 가 있는 달만 늘어 보임).
"""
import math
import re
from collections import Counter, defaultdict
from datetime import date

from . import glossary, hotterms, orgreports, termdefs

CLOUD_MAX = 40        # 워드클라우드에 올릴 용어 수
CLOUD_MIN = 2         # 그 달 기사가 이보다 적은 용어는 올리지 않음
SIZES = 6             # 글자 크기 단계 (wc-1 ~ wc-6)
TIP_ARTICLES = 3      # 마우스를 올렸을 때 보여 줄 대표 기사 수
CMP_MIN = 300         # 늘었나·줄었나 비교: 지난달 '같은 방식 기사'가 이보다 적으면 비교 보류
TIP_REPORTS = 2       # 풍선에 보여 줄 관련 유관기관 보고서 수
MONTH_REPORTS = 12    # 1부 '관련 기관 보고서' 목록에 올릴 수


def _month_bounds(month_d: date):
    from .report import add_months
    return add_months(month_d, -1), month_d, add_months(month_d, 1)


def terms() -> list[dict]:
    """[{pk, name, finder, definition, def_by}] — 제외하지 않은 업계 동향 용어(잡음 꼴 빼고).
    업계 동향 용어가 아직 없으면 기본 IT 용어 사전(업무시스템 분류 빼고)"""
    from .models import HotTerm
    known = {hotterms._key(t): (a, c) for t, a, c in glossary.load_terms()}
    out = []
    rows = list(HotTerm.objects.exclude(status=HotTerm.Status.IGNORED))
    for h in rows:
        if hotterms.is_noise_term(h, set(known)):   # 잡음 꼴·뜻 모르는 짧은 약어(MBC·RAN 등)
            continue
        al = [a.strip() for a in h.aliases.split("|") if a.strip()] + known.get(hotterms._key(h.name), ([], ""))[0]
        if not any(glossary.is_exact(a) and hotterms._key(glossary.bare(a)) == hotterms._key(h.name) for a in al):
            al.append(h.name)
        d, by = definition_of(h)
        out.append({"pk": h.pk, "name": h.name, "finder": glossary.Finder(al), "definition": d, "def_by": by})
    if not rows:
        for name, al, cat in glossary.load_terms():
            if cat != "업무시스템":
                out.append({"pk": None, "name": name, "finder": glossary.Finder(al + [name]),
                            "definition": termdefs.builtin(name), "def_by": "builtin" if termdefs.builtin(name) else ""})
    return out


def definition_of(h) -> tuple[str, str]:
    """(설명, 출처) — 관리 화면에서 적은 설명이 먼저, 없으면 기본 설명(termdefs)"""
    if (h.definition or "").strip():
        return h.definition.strip(), h.definition_by or "manual"
    b = termdefs.builtin(h.name)
    return (b, "builtin") if b else ("", "")


def _low(t: str) -> str:
    low = t.lower()
    return low if len(low) == len(t) else "".join(c if len(c.lower()) != 1 else c.lower() for c in t)


def _articles(since: date, until: date):
    from .models import NewsArticle
    return list(NewsArticle.objects.filter(day__gte=since, day__lt=until)
                .values("id", "title", "desc", "day", "press", "source", "link", "query"))


def _size(n: int, lo: int, hi: int) -> int:
    if hi <= lo:
        return SIZES // 2 + 1
    return 1 + round((SIZES - 1) * (math.log(n) - math.log(lo)) / (math.log(hi) - math.log(lo)))


def _center_out(rows: list) -> list:
    """큰 말이 가운데 오게 늘어놓기: 1등 가운데, 2·3등 양옆 …"""
    left, right = [], []
    for i, r in enumerate(rows):
        (right if i % 2 == 0 else left).append(r)
    return left[::-1] + right


def _art(a) -> dict:
    return {"title": a["title"], "link": a["link"], "press": a["press"] or a["source"], "day": a["day"].isoformat()}


def cloud(month_d: date, rfp_counts: dict | None = None) -> dict:
    """한 달 워드클라우드 자료 (Report.data["news"] 로 저장 — 그 시점 모습 그대로 남김).
    rfp_counts: 용어 → 그 말이 나온 제안요청서 사업 수 (없으면 hotterms.find_in_rfps_cached 로 셈)"""
    prev_b, cur_b, end = _month_bounds(month_d)
    arts = _articles(prev_b, end)
    cur = [a for a in arts if a["day"] >= cur_b]
    n_cur, n_prev = len(cur), len(arts) - len(cur)
    if rfp_counts is None:
        try:
            rfp_counts = {r["term"]: r["n_projects"] for r in hotterms.find_in_rfps_cached()}
        except Exception:
            rfp_counts = {}
    from .articles import SEEDS
    seeds = {hotterms._key(q) for q in SEEDS}
    texts = [(a, _low(f"{a['title']} {a['desc']}"), hotterms._key(a["query"] or "")) for a in arts]
    is_cmp = lambda a, qk: a["source"] == "Google 뉴스" and qk in seeds
    base_cur = sum(1 for a, _l, qk in texts if a["day"] >= cur_b and is_cmp(a, qk))
    base_prev = sum(1 for a, _l, qk in texts if a["day"] < cur_b and is_cmp(a, qk))
    reps = orgreports.in_range(cur_b, end)   # 유관기관 보고서: 근거 자료로만 붙임 (기사 수·증감에는 안 넣음)
    rows = []
    for t in terms():
        hit_cur, n_p, c_cur, c_prev, tk = [], 0, 0, 0, hotterms._key(t["name"])
        for a, low, qk in texts:
            # 그 용어로 검색해 모은 기사는 세지 않음: 승인한 용어만 Google 뉴스에서 따로 찾으므로, 세면 승인한 용어만 커짐
            if qk and tk in qk:
                continue
            if t["finder"].search(low):
                cur_m = a["day"] >= cur_b
                if cur_m:
                    hit_cur.append(a)
                else:
                    n_p += 1
                if is_cmp(a, qk):
                    if cur_m:
                        c_cur += 1
                    else:
                        c_prev += 1
        if len(hit_cur) < CLOUD_MIN:
            continue
        hit_cur.sort(key=lambda a: (a["source"] == "Google 뉴스", -a["day"].toordinal()))   # 매체 RSS(요약 있음)·최근 것 먼저
        sc = c_cur / base_cur * 1000 if base_cur else 0
        sp = c_prev / base_prev * 1000 if base_prev else 0
        if base_prev < CMP_MIN or not base_cur:
            trend = "hold"
        elif c_prev == 0:
            trend = "new" if c_cur >= CLOUD_MIN else "same"
        else:
            trend = "up" if sc >= sp * 1.5 else ("down" if sc <= sp / 1.5 else "same")
        rows.append({"pk": t["pk"], "k": t["name"], "cur": len(hit_cur), "prev": n_p, "trend": trend,
                     "cmp_cur": c_cur, "cmp_prev": c_prev, "per_k": round(sc, 1), "prev_per_k": round(sp, 1),
                     "definition": t["definition"], "def_by": t["def_by"],
                     "rfp": rfp_counts.get(t["name"], 0),
                     "articles": [_art(a) for a in hit_cur[:TIP_ARTICLES]],
                     "_finder": t["finder"]})
    rows.sort(key=lambda r: (-r["cur"], r["k"]))
    rows = rows[:CLOUD_MAX]
    used = {}   # 보고서 id → {"r": 보고서, "terms": [용어], "title": 용어가 제목에 나왔나}
    for r in rows:
        f = r.pop("_finder")
        hit = orgreports.matching(f, reps)
        r["reports"] = len(hit)
        r["report_items"] = [orgreports.brief(x) for x in hit[:TIP_REPORTS]]
        for x in hit:
            u = used.setdefault(x["id"], {"r": x, "terms": [], "title": False})
            u["terms"].append(r["k"])
            u["title"] = u["title"] or bool(f.search(x["_t"]))
    # 1부 '관련 기관 보고서': 용어가 제목에 나온 것 → 용어가 많이 걸린 것 → 최근 것
    org = sorted(used.values(), key=lambda u: (not u["title"], -len(u["terms"]), -u["r"]["day"].toordinal()))[:MONTH_REPORTS]
    if rows:
        lo, hi = min(r["cur"] for r in rows), max(r["cur"] for r in rows)
        for r in rows:
            r["size"] = _size(r["cur"], lo, hi)
    return {"articles": n_cur, "prev_articles": n_prev, "window": [cur_b.isoformat(), end.isoformat()],
            "cmp_articles": base_cur, "cmp_prev_articles": base_prev, "cmp_min": CMP_MIN,
            "terms": rows, "cloud": [r["k"] for r in _center_out(rows)],
            "org_reports": [dict(orgreports.brief(u["r"], desc=220), terms=u["terms"][:5]) for u in org],
            "org_reports_total": len(reps), "org_reports_matched": len(used),
            "org_publishers": Counter(r["publisher"] or "기타" for r in reps).most_common(),
            "sources": sorted({a["press"] or a["source"] for a in cur if a["source"] != "Google 뉴스"})[:40]}


# ---------------------------------------------------------------- 이번 주 뜨는 용어 (업계 동향 용어 화면)

WEEK_DAYS = 7
WEEK_MIN = 3          # 이번 주 기사가 이보다 적으면 올리지 않음
WEEK_RISE = 1.5       # 기사 1,000건당 비율이 지난주의 이 배 이상이면 '뜸'
WEEK_BARS = 12
WEEK_CMP_MIN = 300   # 두 주 중 비교 기사가 이보다 적으면 '방향만 참고' 표시


def week(today: date | None = None) -> dict:
    """최근 7일 vs 그 앞 7일, 기사가 갑자기 늘었거나 새로 나온 용어. 저장하지 않고 화면에서 계산(1시간 캐시).
    매체 RSS 는 최근 기사만 주므로 지난주 몫이 거의 없다 → 늘었나는 두 주 모두 같은 방식(Google 뉴스 기본 검색어)으로 모은
    기사만, 그 기사 1,000건당 비율로 비교한다 (월간 워드클라우드와 같은 규칙). 보여 주는 숫자도 그 비교 기사 수"""
    from datetime import timedelta
    from .articles import SEEDS
    today = today or date.today()
    end = today + timedelta(days=1)
    cur_b, prev_b = end - timedelta(days=WEEK_DAYS), end - timedelta(days=2 * WEEK_DAYS)
    seeds = {hotterms._key(q) for q in SEEDS}
    arts = [a for a in _articles(prev_b, end) if a["source"] == "Google 뉴스" and hotterms._key(a["query"] or "") in seeds]
    texts = [(a["day"] >= cur_b, _low(f"{a['title']} {a['desc']}"), a) for a in arts]
    n_cur = sum(1 for c, *_ in texts if c)
    n_prev = len(texts) - n_cur
    rows = []
    for t in terms():
        cur, prev = [], 0
        for is_cur, low, a in texts:
            if t["finder"].search(low):
                if is_cur:
                    cur.append(a)
                else:
                    prev += 1
        if len(cur) < WEEK_MIN:
            continue
        rc = len(cur) / n_cur * 1000 if n_cur else 0
        rp = prev / n_prev * 1000 if n_prev else 0
        if prev and rc < rp * WEEK_RISE:
            continue
        cur.sort(key=lambda a: -a["day"].toordinal())
        rows.append({"pk": t["pk"], "k": t["name"], "cur": len(cur), "prev": prev, "new": prev == 0,
                     "x": round(rc / rp, 1) if prev else None, "definition": t["definition"],
                     "article": _art(cur[0])})
    rows.sort(key=lambda r: (-(r["cur"] - r["prev"]), r["k"]))   # 많이 는 순
    rows = rows[:WEEK_BARS]
    top = max([max(r["cur"], r["prev"]) for r in rows] + [1])
    for r in rows:
        r["w_cur"], r["w_prev"] = _w(r["cur"], top), _w(r["prev"], top)
    return {"rows": rows, "articles": n_cur, "prev_articles": n_prev, "enough": min(n_cur, n_prev) >= WEEK_CMP_MIN,
            "window": [cur_b.isoformat(), today.isoformat()], "prev_window": [prev_b.isoformat(), (cur_b - timedelta(days=1)).isoformat()]}


def _week_key() -> str:
    return f"newstrend.week:{date.today().isoformat()}"


def week_forget():
    """용어를 제거했을 때 '이번 주 뜨는 용어' 캐시를 비움"""
    from django.core.cache import cache
    cache.delete(_week_key())


def week_cached(timeout: int = 3600) -> dict:
    from django.core.cache import cache
    key = _week_key()
    res = cache.get(key)
    if res is None:
        res = week()
        cache.set(key, res, timeout)
    return res


TREND_LABEL = {"new": "신규", "up": "증가", "same": "유지", "down": "감소", "hold": "비교 보류"}
TOP_BARS = 15        # '기사 많은 용어' 막대 수
CHANGE_BARS = 10     # '지난달과 비교' 막대 수
REPORT_BARS = 10     # '용어별 기관 보고서' 막대 수


def _w(n, top) -> int:
    return round(n / top * 100) if top else 0


RFP_MAIN = 20   # 2×2: 제안요청서 사업이 이만큼 이상이면 'RFP 많음'


def quadrant(rows: list) -> dict:
    """1부 맨 앞 '보도량 × 제안요청서 반영' 2×2 (T-9). 보도 기준 = 그 달 용어 기사 수 중앙값, RFP 기준 = RFP_MAIN 사업.
    RFP 0건인 용어(주로 서비스·회사 이름)는 '검토 후보'에 넣지 않고 none 으로 따로 둔다"""
    rows = [r for r in rows if r.get("cur")]
    if not rows or not any("rfp" in r for r in rows):
        return {}
    cur = sorted(r["cur"] for r in rows)
    mid = cur[len(cur) // 2]
    item = lambda r: {"k": r["k"], "pk": r.get("pk"), "cur": r["cur"], "rfp": r.get("rfp", 0), "trend": r.get("trend", "same")}
    hot = lambda r: r["cur"] >= mid
    pick = lambda f, key: [item(r) for r in sorted((r for r in rows if f(r)), key=key)]
    by_rfp, by_cur = (lambda r: (-r.get("rfp", 0), -r["cur"], r["k"])), (lambda r: (-r["cur"], -r.get("rfp", 0), r["k"]))
    return {
        "mid": mid, "rfp_main": RFP_MAIN,
        "main": pick(lambda r: hot(r) and r.get("rfp", 0) >= RFP_MAIN, by_rfp),
        "early": pick(lambda r: hot(r) and 0 < r.get("rfp", 0) < RFP_MAIN, by_cur),
        "settled": pick(lambda r: not hot(r) and r.get("rfp", 0) >= RFP_MAIN, by_rfp),
        "watch": pick(lambda r: not hot(r) and 0 < r.get("rfp", 0) < RFP_MAIN, by_cur),
        "none": pick(lambda r: not r.get("rfp"), by_cur),
    }


def charts(news: dict) -> dict:
    """리포트 1부 그래프용 값 (저장된 news 로 화면에서 계산 → 예전 리포트도 다시 만들지 않고 그래프가 나옴)"""
    rows = news.get("terms", [])
    mix = Counter(r.get("trend", "same") for r in rows)
    n = len(rows) or 1
    mix_rows = [{"key": k, "label": TREND_LABEL[k], "n": mix[k], "w": round(mix[k] / n * 100, 1)}
                for k in ("new", "up", "same", "down", "hold") if mix[k]]
    top = sorted(rows, key=lambda r: -r["cur"])[:TOP_BARS]
    hi = max([r["cur"] for r in top] + [1])
    top = [dict(r, w=_w(r["cur"], hi), tl=TREND_LABEL.get(r.get("trend"), "")) for r in top]
    # 지난달과 비교: 두 달 모두 같은 방식으로 모은 기사 1,000건당 (비교 보류 용어는 뺌)
    ch = [r for r in rows if r.get("trend") in ("new", "up", "down")]
    ch.sort(key=lambda r: -abs(r.get("per_k", 0) - r.get("prev_per_k", 0)))
    ch = ch[:CHANGE_BARS]
    hi = max([max(r.get("per_k", 0), r.get("prev_per_k", 0)) for r in ch] + [0.1])
    change = [{"k": r["k"], "pk": r.get("pk"), "trend": r["trend"], "tl": TREND_LABEL[r["trend"]],
               "cur": r.get("per_k", 0), "prev": r.get("prev_per_k", 0),
               "w_cur": _w(r.get("per_k", 0), hi), "w_prev": _w(r.get("prev_per_k", 0), hi)} for r in ch]
    reps = sorted((r for r in rows if r.get("reports")), key=lambda r: (-r["reports"], r["k"]))[:REPORT_BARS]
    hi = max([r["reports"] for r in reps] + [1])
    reps = [dict(r, w=_w(r["reports"], hi)) for r in reps]
    return {
        "kpi": {"articles": news.get("articles", 0), "terms": len(rows), "new": mix["new"], "up": mix["up"],
                "down": mix["down"], "reports": news.get("org_reports_total"), "matched": news.get("org_reports_matched")},
        "mix": mix_rows, "held": bool(rows) and mix["hold"] == len(rows),
        "top": top, "change": change, "reports": reps, "quad": quadrant(rows),
    }


def current_definitions(news: dict) -> dict:
    """저장된 리포트의 용어 설명을 지금 설명으로 (리포트를 만든 뒤 관리자가 고치거나 AI 초안을 붙인 설명이 화면·인쇄 부록에 보이게).
    지금 설명이 없으면 저장된 설명을 그대로 둠. 기사 수 같은 숫자는 그대로"""
    terms = news.get("terms") or []
    if not terms:
        return news
    from .models import HotTerm
    now = {}
    for h in HotTerm.objects.filter(name__in=[r["k"] for r in terms]):
        d, by = definition_of(h)
        if d:
            now[h.name] = (d, by)
    if not now:
        return news
    return {**news, "terms": [dict(r, definition=now[r["k"]][0], def_by=now[r["k"]][1]) if r["k"] in now else r for r in terms]}


def without_ignored(news: dict) -> dict:
    """저장된 리포트 자료에서 나중에 관리자가 '제외'한 용어를 뺀 사본 (워드클라우드·그래프·보고서 표 모두).
    용어만 남았던 보고서는 표에서도 뺀다. 기사 수 같은 합계는 그대로 둔다"""
    terms = news.get("terms") or []
    if not terms:
        return news
    from .models import HotTerm
    gone = set(HotTerm.objects.filter(status=HotTerm.Status.IGNORED, name__in=[r["k"] for r in terms]).values_list("name", flat=True))
    if not gone:
        return news
    reports = []
    for x in news.get("org_reports") or []:
        left = [t for t in x.get("terms", []) if t not in gone]
        if left or not x.get("terms"):
            reports.append(dict(x, terms=left))
    return {**news, "terms": [r for r in terms if r["k"] not in gone], "cloud": [k for k in news.get("cloud", []) if k not in gone],
            "org_reports": reports, "org_reports_matched": len(reports) if "org_reports_matched" in news else None}


def cloud_rows(news: dict) -> list[dict]:
    """저장된 cloud 자료 → 워드클라우드에 늘어놓을 순서의 용어 목록"""
    by = {r["k"]: r for r in news.get("terms", [])}
    return [by[k] for k in news.get("cloud", []) if k in by]


# ---------------------------------------------------------------- 용어 화면

REPORT_LIMIT = 20    # 용어 화면에 보여 줄 유관기관 보고서 수


def term_page(h, months: int = 12, limit: int = 60, rfp_rows: list | None = None) -> dict:
    """용어 하나: 설명 · 최근 months 달 월별 기사 수 · 기사 목록(최근 limit 건) · 그 말이 나온 제안요청서 사업 · 사업명에 든 사업.
    rfp_rows: 미리 구한 hotterms.find_in_rfps 결과 (없으면 find_in_rfps_cached — 문서가 늘면 약 20초 다시 계산)"""
    from .models import NewsArticle, Project
    from .report import add_months, month_str
    known = {hotterms._key(t): (a, c) for t, a, c in glossary.load_terms()}
    al = [a.strip() for a in h.aliases.split("|") if a.strip()] + known.get(hotterms._key(h.name), ([], ""))[0]
    if not any(glossary.is_exact(a) and hotterms._key(glossary.bare(a)) == hotterms._key(h.name) for a in al):
        al.append(h.name)
    f = glossary.Finder(al)
    first = add_months(date.today().replace(day=1), -(months - 1))
    per, hits = defaultdict(int), []
    tk = hotterms._key(h.name)
    for a in NewsArticle.objects.filter(day__gte=first).order_by("-day", "-id").values(
            "title", "desc", "day", "press", "source", "link", "query").iterator():
        if f.search(_low(f"{a['title']} {a['desc']}")):
            if len(hits) < limit:
                hits.append(dict(_art(a), desc=a["desc"][:200]))   # 기사 목록은 모두 보여 줌
            if not (a["query"] and tk in hotterms._key(a["query"])):
                per[month_str(a["day"])] += 1                      # 월별 수는 워드클라우드와 같게: 그 용어로 검색해 모은 기사는 뺌
    series = [(month_str(add_months(first, i)), per.get(month_str(add_months(first, i)), 0)) for i in range(months)]
    top = max([n for _m, n in series] + [1])
    rows = rfp_rows if rfp_rows is not None else hotterms.find_in_rfps_cached()
    rfps = next((r for r in rows if r["term"] == h.name), None)
    named = [p for p in Project.objects.only("name", "org", "first_seen", "amount").order_by("-first_seen")
             if f.search(_low(p.name))][:30]
    reps = orgreports.matching(f, orgreports.in_range(first))
    d, by = definition_of(h)
    return {"definition": d, "def_by": by, "series": [{"m": m, "n": n, "w": round(n / top * 100)} for m, n in series],
            "reports": [orgreports.brief(x, desc=300) for x in reps[:REPORT_LIMIT]], "reports_n": len(reps),
            "total": sum(per.values()), "articles": hits, "aliases": al,
            "rfp_projects": (rfps or {}).get("projects", [])[:30], "rfp_n": (rfps or {}).get("n_projects", 0),
            "named": named}


# ---------------------------------------------------------------- 로컬 AI 설명 초안

DEFINE_SYSTEM = ("너는 공공기관 정보화 담당자에게 IT 용어를 설명한다. 주어진 기사·기관 보고서의 제목·요약만 근거로, "
                 "용어가 무엇인지 한국어 두 문장 이내로 쓴다. 기사에 없는 숫자·사실은 쓰지 않는다. 설명만 출력한다.")


def define_ai(h, model: str | None = None, n: int = 8) -> str:
    """기사 n 건(+ 관련 유관기관 보고서 3건)을 근거로 로컬 AI 가 쓴 설명 초안 (Ollama 가 없거나 근거가 없으면 '')"""
    from . import llm
    page = term_page(h, months=3, limit=n)
    if not (page["articles"] or page["reports"]) or not llm.available():
        return ""
    ctx = "\n".join([f"- {a['title']} {a.get('desc', '')}" for a in page["articles"]]
                    + [f"- [{r['publisher']} 보고서] {r['title']} {r.get('desc', '')}" for r in page["reports"][:3]])
    out = llm.chat([{"role": "system", "content": DEFINE_SYSTEM},
                    {"role": "user", "content": f"용어: {h.name}\n기사:\n{ctx}"}], model, temperature=0.1, num_predict=200)
    out = re.sub(r"\s+", " ", out or "").strip()
    return out[:400]
