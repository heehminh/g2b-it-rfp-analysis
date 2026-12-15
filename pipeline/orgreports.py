"""ICT 유관기관 보고서 (OrgReport, ITFIND RSS) 저장과 용어별 찾기

- collect(): ITFIND RSS 를 받아 새 보고서만 저장 (articles.collect 가 뉴스와 함께 부름 → fetch_news·hot_terms·매일 수집·3시간마다 피드)
- matching(): 업계 동향 용어(Finder)가 제목·요약에 나온 보고서 — 제목에 나온 것 먼저, 최근 것 먼저
보고서는 리포트 1부 워드클라우드의 기사 수·증감·용어 뽑기에는 넣지 않는다 (근거 자료로만 붙임).
"""
from datetime import date

from django.db import transaction

from .sources import itfind

KIND_LABEL = {"periodical": "IITP 간행물", "trend": "유관기관 동향", "analysis": "분석 리포트", "all": "ITFIND"}


@transaction.atomic
def save_items(items) -> int:
    """새로 저장한 건수. 같은 ITFIND 번호가 이미 있으면 건너뜀"""
    from .models import OrgReport
    rows, seen = [], set()
    for it in items:
        ident = (it.get("identifier") or "").strip()
        if not ident or ident in seen or not it.get("title") or not it.get("day"):
            continue
        seen.add(ident)
        rows.append(OrgReport(identifier=ident[:40], title=it["title"][:500], desc=(it.get("desc") or "")[:8000],
                              publisher=(it.get("publisher") or "")[:100], kind=(it.get("kind") or "")[:20],
                              link=(it.get("link") or "")[:1000], day=it["day"]))
    have = set(OrgReport.objects.filter(identifier__in=[r.identifier for r in rows]).values_list("identifier", flat=True))
    new = [r for r in rows if r.identifier not in have]
    OrgReport.objects.bulk_create(new)
    return len(new)


def collect(log=None) -> dict:
    """반환: {"got": 받은 수, "new": 새로 저장}"""
    items = itfind.fetch_all(log=log)
    return {"got": len(items), "new": save_items(items)}


def _low(t: str) -> str:
    from .newstrend import _low as low
    return low(t)


def in_range(since: date | None = None, until: date | None = None) -> list[dict]:
    """기간 [since, until) 의 보고서 (찾기용으로 소문자 글을 붙임)"""
    from .models import OrgReport
    qs = OrgReport.objects.all()
    if since:
        qs = qs.filter(day__gte=since)
    if until:
        qs = qs.filter(day__lt=until)
    rows = list(qs.order_by("-day", "-id").values("id", "title", "desc", "publisher", "kind", "link", "day"))
    for r in rows:
        r["_t"], r["_d"] = _low(r["title"]), _low(r["desc"])
    return rows


def matching(finder, rows: list[dict]) -> list[dict]:
    """finder(glossary.Finder) 가 제목이나 요약에 나온 보고서. 제목에 나온 것 먼저 (rows 는 최근 것부터)"""
    title, body = [], []
    for r in rows:
        if finder.search(r["_t"]):
            title.append(r)
        elif finder.search(r["_d"]):
            body.append(r)
    return title + body


def brief(r: dict, desc: int = 0) -> dict:
    """화면·리포트 JSON 에 넣을 모양"""
    out = {"title": r["title"], "publisher": r["publisher"], "kind": KIND_LABEL.get(r["kind"], r["kind"]),
           "link": r["link"], "day": r["day"].isoformat()}
    if desc:
        d = r["desc"] or ""
        out["desc"] = d if len(d) <= desc else d[:desc].rstrip() + "…"
    return out
