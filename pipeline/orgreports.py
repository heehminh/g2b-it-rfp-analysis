"""ICT 유관기관 보고서 (OrgReport, ITFIND RSS) 저장과 용어별 찾기

- collect(): ITFIND RSS 를 받아 새 보고서만 저장 (articles.collect 가 뉴스와 함께 부름 → fetch_news·hot_terms·매일 수집·3시간마다 피드)
- backfill(): 지난 자료를 ITFIND 웹 목록(기간 검색)과 상세 화면(요약)에서 채움. 이미 있는 번호는 건너뜀 → 멈추면 다시 실행
- matching(): 업계 동향 용어(Finder)가 제목·요약에 나온 보고서 — 제목에 나온 것 먼저, 최근 것 먼저
보고서는 리포트 1부 워드클라우드의 기사 수·증감·용어 뽑기에는 넣지 않는다 (근거 자료로만 붙임).
"""
import time
from datetime import date

from django.db import transaction

from .sources import itfind

KIND_LABEL = {"periodical": "정기간행물", "trend": "기술·산업 동향", "analysis": "분석 리포트", "all": "ITFIND"}
PAUSE = 0.5          # 웹 목록·상세 요청 사이 쉬는 초 (ITFIND 에 부담을 덜 주게)
MAX_FAILS = 5        # 잇따라 이만큼 실패하면 멈춤 (사이트가 막히거나 내려감)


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


LOCK_WAIT = 30      # 다른 작업이 DB 를 쓰고 있어 'database is locked' 이면 기다렸다 다시 (초)
LOCK_TRIES = 5


def _save_retry(items, log=None, wait: float = LOCK_WAIT, tries: int = LOCK_TRIES) -> int:
    """save_items 를 'database is locked' 때 wait 초씩 기다리며 tries 번까지 다시 (제안요청서 받기 등과 같이 돌 때)"""
    from django.db import OperationalError
    for i in range(tries):
        try:
            return save_items(items)
        except OperationalError as e:
            if "locked" not in str(e) or i == tries - 1:
                raise
            if log:
                log("DB", f"{e} → {wait:.0f}초 기다렸다 다시")
            time.sleep(wait)
    return 0


class Stopped(Exception):
    """ITFIND 요청이 잇따라 실패해 멈춤"""


def backfill(since: date, until: date | None = None, lists=None, log=None, progress=None,
             pause: float = PAUSE, max_fails: int = MAX_FAILS) -> dict:
    """since~until(기본 오늘) 에 발행한 보고서를 웹 목록에서 찾아, 아직 없는 것만 상세 화면에서 요약을 받아 저장.
    목록 한 페이지(50건)마다 저장하므로 멈춰도 받은 것은 남고, 다시 실행하면 이미 있는 번호는 건너뛴다.
    progress(목록 주소, 페이지, 마지막 페이지, 새로 저장 수) 를 페이지마다 부른다.
    반환: {"listed": 목록에서 본 수, "new": 새로 저장, "requests": 요청 수, "stopped": 실패가 이어져 멈췄나}"""
    from .models import OrgReport
    until = until or date.today()
    res = {"listed": 0, "new": 0, "requests": 0, "stopped": False}
    fails = 0

    def call(fn, *a):
        nonlocal fails
        res["requests"] += 1
        try:
            out = fn(*a)
            fails = 0
            return out
        except Exception as e:
            fails += 1
            if log:
                log("ITFIND", f"{a[0] if a else ''}: {e}")
            if fails >= max_fails:
                raise Stopped(f"ITFIND 요청이 {fails}번 잇따라 실패했습니다 ({e}).") from e
            return None
        finally:
            time.sleep(pause)

    try:
        for path in (lists or itfind.LISTS):
            page, last = 1, 1
            while page <= last:
                got = call(itfind.list_page, path, since, until, page)
                if got is None:
                    page += 1
                    continue
                rows, last = got
                res["listed"] += len(rows)
                have = set(OrgReport.objects.filter(identifier__in=[r["identifier"] for r in rows])
                           .values_list("identifier", flat=True))
                todo = []
                for r in rows:
                    if r["identifier"] in have:
                        continue
                    d = call(itfind.detail, r["detail"])
                    if d is None:   # 상세를 못 받으면 저장하지 않음 → 다음 실행 때 다시
                        continue
                    todo.append({**r, "desc": d["desc"], "link": d["link"] or itfind.BASE + r["detail"].lstrip("/")})
                n = _save_retry(todo, log)
                res["new"] += n
                if progress:
                    progress(path, page, last, n)
                page += 1
    except Stopped as e:
        res["stopped"] = True
        if log:
            log("ITFIND", e)
    return res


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
