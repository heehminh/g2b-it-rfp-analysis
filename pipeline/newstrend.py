"""요즘 IT에서 뜨는 말: 저장한 IT 뉴스 기사(NewsArticle)에서 업계 동향 용어가 나온 기사 수를 센다.

- 리포트 1부 워드클라우드(cloud): 그 달 기사에서 용어마다 나온 기사 수 · 지난달과 비교 · 설명 · 대표 기사
- 용어 화면(term_page): 설명 · 월별 기사 수 · 기사 목록 · 그 말이 나온 제안요청서·사업명
용어 = 관리 화면의 업계 동향 용어 중 '제외'하지 않은 것(잡음 꼴 '통해 AI' 등은 뺌). 별칭으로도 찾는다.
한 기사에 여러 번 나와도 1건. 기사 = 제목 + 요약(Google 뉴스로 모은 기사는 제목만).
워드클라우드에서는 그 용어를 검색어로 모은 기사는 세지 않는다 (승인한 용어만 따로 검색하므로 공평하게).
"""
import math
import re
from collections import defaultdict
from datetime import date

from . import glossary, hotterms, termdefs

CLOUD_MAX = 40        # 워드클라우드에 올릴 용어 수
CLOUD_MIN = 2         # 그 달 기사가 이보다 적은 용어는 올리지 않음
SIZES = 6             # 글자 크기 단계 (wc-1 ~ wc-6)
TIP_ARTICLES = 3      # 마우스를 올렸을 때 보여 줄 대표 기사 수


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
        if h.status != HotTerm.Status.APPROVED and hotterms.is_noise(h.name):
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
    texts = [(a, _low(f"{a['title']} {a['desc']}"), hotterms._key(a["query"] or "")) for a in arts]
    rows = []
    for t in terms():
        hit_cur, n_p, tk = [], 0, hotterms._key(t["name"])
        for a, low, qk in texts:
            # 그 용어로 검색해 모은 기사는 세지 않음: 승인한 용어만 Google 뉴스에서 따로 찾으므로, 세면 승인한 용어만 커짐
            if qk and tk in qk:
                continue
            if t["finder"].search(low):
                if a["day"] >= cur_b:
                    hit_cur.append(a)
                else:
                    n_p += 1
        if len(hit_cur) < CLOUD_MIN:
            continue
        hit_cur.sort(key=lambda a: (a["source"] == "Google 뉴스", -a["day"].toordinal()))   # 매체 RSS(요약 있음)·최근 것 먼저
        sc, sp = len(hit_cur) / n_cur * 1000 if n_cur else 0, n_p / n_prev * 1000 if n_prev else 0
        trend = "new" if n_p == 0 else ("up" if sc >= sp * 1.5 else ("down" if sc <= sp / 1.5 else "same"))
        rows.append({"pk": t["pk"], "k": t["name"], "cur": len(hit_cur), "prev": n_p, "trend": trend,
                     "per_k": round(sc, 1), "prev_per_k": round(sp, 1),
                     "definition": t["definition"], "def_by": t["def_by"],
                     "rfp": rfp_counts.get(t["name"], 0),
                     "articles": [_art(a) for a in hit_cur[:TIP_ARTICLES]]})
    rows.sort(key=lambda r: (-r["cur"], r["k"]))
    rows = rows[:CLOUD_MAX]
    if rows:
        lo, hi = min(r["cur"] for r in rows), max(r["cur"] for r in rows)
        for r in rows:
            r["size"] = _size(r["cur"], lo, hi)
    return {"articles": n_cur, "prev_articles": n_prev, "window": [cur_b.isoformat(), end.isoformat()],
            "terms": rows, "cloud": [r["k"] for r in _center_out(rows)],
            "sources": sorted({a["press"] or a["source"] for a in cur if a["source"] != "Google 뉴스"})[:40]}


def cloud_rows(news: dict) -> list[dict]:
    """저장된 cloud 자료 → 워드클라우드에 늘어놓을 순서의 용어 목록"""
    by = {r["k"]: r for r in news.get("terms", [])}
    return [by[k] for k in news.get("cloud", []) if k in by]


# ---------------------------------------------------------------- 용어 화면

def term_page(h, months: int = 12, limit: int = 60) -> dict:
    """용어 하나: 설명 · 최근 months 달 월별 기사 수 · 기사 목록(최근 limit 건) · 그 말이 나온 제안요청서 사업 · 사업명에 든 사업"""
    from .models import NewsArticle, Project
    from .report import add_months, month_str
    known = {hotterms._key(t): (a, c) for t, a, c in glossary.load_terms()}
    al = [a.strip() for a in h.aliases.split("|") if a.strip()] + known.get(hotterms._key(h.name), ([], ""))[0]
    if not any(glossary.is_exact(a) and hotterms._key(glossary.bare(a)) == hotterms._key(h.name) for a in al):
        al.append(h.name)
    f = glossary.Finder(al)
    first = add_months(date.today().replace(day=1), -(months - 1))
    per, hits = defaultdict(int), []
    for a in NewsArticle.objects.filter(day__gte=first).order_by("-day", "-id").values(
            "title", "desc", "day", "press", "source", "link").iterator():
        if f.search(_low(f"{a['title']} {a['desc']}")):
            per[month_str(a["day"])] += 1
            if len(hits) < limit:
                hits.append(dict(_art(a), desc=a["desc"][:200]))
    series = [(month_str(add_months(first, i)), per.get(month_str(add_months(first, i)), 0)) for i in range(months)]
    top = max([n for _m, n in series] + [1])
    rfps = next((r for r in hotterms.find_in_rfps_cached() if r["term"] == h.name), None)
    named = [p for p in Project.objects.only("name", "org", "first_seen", "amount").order_by("-first_seen")
             if f.search(_low(p.name))][:30]
    d, by = definition_of(h)
    return {"definition": d, "def_by": by, "series": [{"m": m, "n": n, "w": round(n / top * 100)} for m, n in series],
            "total": sum(per.values()), "articles": hits, "aliases": al,
            "rfp_projects": (rfps or {}).get("projects", [])[:30], "rfp_n": (rfps or {}).get("n_projects", 0),
            "named": named}


# ---------------------------------------------------------------- 로컬 AI 설명 초안

DEFINE_SYSTEM = ("너는 공공기관 정보화 담당자에게 IT 용어를 설명한다. 주어진 기사 제목·요약만 근거로, "
                 "용어가 무엇인지 한국어 두 문장 이내로 쓴다. 기사에 없는 숫자·사실은 쓰지 않는다. 설명만 출력한다.")


def define_ai(h, model: str | None = None, n: int = 8) -> str:
    """기사 n 건을 근거로 로컬 AI 가 쓴 설명 초안 (Ollama 가 없거나 기사가 없으면 '')"""
    from . import llm
    page = term_page(h, months=3, limit=n)
    if not page["articles"] or not llm.available():
        return ""
    ctx = "\n".join(f"- {a['title']} {a.get('desc', '')}" for a in page["articles"])
    out = llm.chat([{"role": "system", "content": DEFINE_SYSTEM},
                    {"role": "user", "content": f"용어: {h.name}\n기사:\n{ctx}"}], model, temperature=0.1, num_predict=200)
    out = re.sub(r"\s+", " ", out or "").strip()
    return out[:400]
