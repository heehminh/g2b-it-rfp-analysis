"""IT 뉴스 기사 저장 (NewsArticle)

- collect(): RSS 피드 전부 + Google 뉴스 검색(검색어마다 최근 며칠)을 받아 새 기사만 저장
- backfill(): Google 뉴스 검색을 기간별(기본 7일씩)로 나눠 지난 기사를 채움 (검색어 하나·기간 하나에 최대 100건)
- recent(): 최근 N일 기사 → 업계 동향 용어 뽑기(hotterms.rank)의 입력

같은 기사는 링크가 같거나 제목 열쇠(news.title_key)가 같으면 한 번만 저장한다.
Google 뉴스 링크는 리다이렉트 주소라 매체 RSS 의 링크와 달라도 제목이 같으면 같은 기사로 본다.
"""
import os
import random
import time
from datetime import date, timedelta

from django.db import transaction

from .sources import news

# Google 뉴스에서 늘 검색하는 말 (IT 전반 + 지금 눈여겨보는 말). '승인'한 업계 동향 용어도 함께 검색한다(HotTerm.search 또는 이름).
# 음식 피클처럼 뜻이 여럿인 이름은 다른 말을 붙여 검색한다.
SEEDS = [
    "인공지능", "생성형 AI", "AI 에이전트", "에이전틱 AI", "피지컬 AI", "소버린 AI", "공공 AI", "AI 전환",
    "모두의 AI", "피클 에이전트", "메타 뮤즈", "디지털플랫폼정부", "공공 클라우드", "클라우드 네이티브",
    "제로트러스트", "사이버보안", "개인정보 보호", "공공 데이터", "데이터 플랫폼", "소프트웨어 산업",
    "공공 SW 사업", "정보화사업", "차세대 시스템", "ERP", "RPA", "디지털 트윈", "양자 암호",
]
GOOGLE_PAUSE = 4.0     # Google 뉴스 검색 사이 쉬는 시간(초). 1초면 100번쯤에서 429 로 막혔다(2026-12-15)


def queries() -> list[str]:
    """Google 뉴스 검색어: SEEDS + 승인한 업계 동향 용어 (같은 말은 한 번)"""
    from .models import HotTerm
    approved = [t.search.strip() or t.name for t in HotTerm.objects.filter(status=HotTerm.Status.APPROVED)]
    seen, out = set(), []
    for q in SEEDS + approved:
        k = news.title_key(q)
        if k and k not in seen:
            seen.add(k)
            out.append(q)
    return out


@transaction.atomic
def save_items(items, today: date | None = None) -> int:
    """기사 목록을 저장하고 새로 저장한 건수를 돌려준다. 링크·제목 열쇠가 이미 있으면 건너뜀"""
    from .models import NewsArticle
    today = today or date.today()
    rows, keys, links = [], set(), set()
    for it in items:
        title = (it.get("title") or "").strip()
        press = it.get("press") or ""
        key = news.title_key(title, press)
        link = (it.get("link") or "").strip() or f"nolink:{key}"
        if not title or not key or key in keys or link in links:
            continue
        keys.add(key)
        links.add(link)
        rows.append(NewsArticle(
            title=title[:500], desc=(it.get("desc") or "")[:4000], link=link[:1000], title_key=key[:500],
            source=(it.get("source") or "")[:50], press=press[:100], query=(it.get("query") or "")[:100],
            day=it.get("day") or today))
    if not rows:
        return 0
    have_k, have_l = set(), set()
    ks, ls = [r.title_key for r in rows], [r.link for r in rows]
    for i in range(0, len(rows), 500):   # SQLite 변수 개수 제한
        have_k |= set(NewsArticle.objects.filter(title_key__in=ks[i:i + 500]).values_list("title_key", flat=True))
        have_l |= set(NewsArticle.objects.filter(link__in=ls[i:i + 500]).values_list("link", flat=True))
    new = [r for r in rows if r.title_key not in have_k and r.link not in have_l]
    NewsArticle.objects.bulk_create(new, batch_size=500)
    return len(new)


class Blocked(Exception):
    """Google 뉴스가 너무 많은 요청이라며 막음(429 등). 기다려도 안 풀려서 이번 수집을 멈춤"""


class DbLocked(Exception):
    """다른 작업(제안요청서 한꺼번에 받기 등)이 DB 를 오래 붙잡아 기다려도 저장하지 못함"""


# DB 가 잠겼을 때(database is locked) 기다렸다 다시. settings 의 timeout(120초)을 넘겨 실패한 뒤의 재시도라
# 한 번에 최대 약 3분, 10번이면 30분쯤 기다림. 2026-12-17 지난 기사 채우기가 제안요청서 받기(g2b_docs)와 같이 돌다
# 120초 만에 죽고 받은 기사도 버렸음 → 같은 기사로 다시 저장해 봄
LOCK_WAIT = 60
LOCK_TRIES = 10


def save_retry(items, today: date | None = None, log=None, wait: float = LOCK_WAIT, tries: int = LOCK_TRIES) -> int:
    """save_items 를 'database is locked' 때 wait 초씩 기다리며 tries 번까지 다시. 그래도 안 되면 DbLocked"""
    from django.db import OperationalError
    for i in range(tries):
        try:
            return save_items(items, today)
        except OperationalError as e:
            if "locked" not in str(e):
                raise
            if i == tries - 1:
                raise DbLocked(f"DB 가 잠겨 {tries}번 다시 해도 기사를 저장하지 못했습니다 ({e}).") from e
            if log:
                log("DB", f"{e} → {wait:.0f}초 기다렸다 다시 ({i + 1}/{tries - 1})")
            time.sleep(wait)
    return 0


def _google(q, after, before, log, backoff: float = 0, tries: int = 1):
    """Google 뉴스 검색 한 번. 막히면(403·429·503) backoff 초 기다렸다 tries 번까지 다시, 그래도 막히면 Blocked.
    그 밖의 오류는 log 로 알리고 빈 목록"""
    for attempt in range(tries):
        try:
            return news.google_search(q, after, before)
        except Exception as e:
            if getattr(e, "code", None) not in (403, 429, 503):
                if log:
                    log(f"{news.GOOGLE} '{q}'", e)
                return []
            if attempt == tries - 1:
                raise Blocked(f"{news.GOOGLE} 이(가) 요청을 막았습니다 ({e}).") from e
            if log:
                log(f"{news.GOOGLE} '{q}'", f"{e} → {backoff:.0f}초 기다렸다 다시")
            time.sleep(backoff)
    return []


CATCHUP_MIN, CATCHUP_MAX = 2, 14


def catchup_days(today: date) -> int:
    """Google 뉴스에서 볼 최근 일수: 마지막으로 Google 뉴스 기사를 받은 날부터 오늘까지 (+1일 여유).
    PC 를 끈 주말·휴가 뒤 첫 수집에서 빠진 날을 채움. 최소 2일, 최대 14일 (더 길면 fetch_news --since 로)"""
    from django.utils import timezone
    from .models import NewsArticle
    last = (NewsArticle.objects.filter(source=news.GOOGLE).exclude(query="")
            .order_by("-fetched").values_list("fetched", flat=True).first())
    if not last:
        return CATCHUP_MIN
    gap = (today - timezone.localtime(last).date()).days + 1
    return max(CATCHUP_MIN, min(CATCHUP_MAX, gap))


def collect(days: int | None = None, google: bool = True, log=None, today: date | None = None,
            reports: bool = True) -> dict:
    """RSS 피드 전부 + (google 이면) 검색어마다 최근 days 일(없으면 catchup_days: 마지막 수집 뒤로 빠진 날까지)
    + (reports 면) ITFIND 유관기관 보고서(OrgReport, 따로 저장).
    반환: {"feeds", "google": 받은 수, "new": 새로 저장, "blocked", "reports": 새 보고서 수, "days": 본 일수}"""
    today = today or date.today()
    if days is None:
        days = catchup_days(today)
    items = news.fetch_all(log=log)
    got = {"feeds": len(items), "google": 0, "blocked": False, "reports": 0}
    if reports:   # 보고서는 뉴스 기사와 따로 쌓음. ITFIND 가 안 돼도 뉴스 수집은 계속
        from . import orgreports
        try:
            got["reports"] = orgreports.collect(log=log)["new"]
        except Exception as e:
            if log:
                log("ITFIND", e)
    new = save_retry(items, today, log)
    if google:
        after = today - timedelta(days=days)
        try:
            for q in queries():
                g = _google(q, after, None, log)
                got["google"] += len(g)
                new += save_retry(g, today, log)
                time.sleep(GOOGLE_PAUSE)
        except Blocked as e:   # 받은 것까지는 저장됨. 다음 수집 때 다시
            got["blocked"] = True
            if log:
                log(news.GOOGLE, e)
    return {**got, "new": new, "days": days}


DONE_FILE = "news_backfill_done.json"   # 05_산출물/logs/ 아래: 다 받은 (검색어, 기간) — 멈췄다 다시 돌리면 이어서


def _done_path():
    from django.conf import settings
    return settings.BASE_DIR / "05_산출물" / "logs" / DONE_FILE


def _load_done() -> set:
    import json
    try:
        return set(json.loads(_done_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def _save_done(done: set):
    """임시 파일에 쓴 뒤 바꿔치기: 쓰는 도중 프로세스가 죽어도 기록이 반쯤 남아 전부 다시 받는 일이 없게"""
    import json
    p = _done_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(sorted(done), ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def windows(since: date, until: date, step: int) -> list[tuple]:
    """[since, until] 을 step 일씩 나눈 (시작, 끝 다음 날) — 최근 기간부터 (최근 달 리포트에 먼저 쓰이도록)"""
    out, start = [], since
    while start <= until:
        out.append((start, min(start + timedelta(days=step), until + timedelta(days=1))))
        start += timedelta(days=step)
    return out[::-1]


COOLDOWN_MAX = 2 * 3600   # 막혔을 때 쉬는 시간 상한(초). 쉴 때마다 두 배로 늘림
JITTER = 0.5               # 검색 사이 쉬는 시간을 ±50% 흔듦 (같은 간격으로 계속 물으면 기계처럼 보임)


def backfill(since: date, until: date | None = None, step: int = 7, qs=None, log=None, progress=None,
             split: bool = False, pause: float | None = None, backoff: float = 300, tries: int = 4,
             resume: bool = True, cooldown: float | None = None) -> dict:
    """since~until(기본 오늘) 을 step 일씩 나눠, 최근 기간부터 검색어마다 Google 뉴스 검색.
    - Google 은 빠르게 100번쯤 물으면 429 로 막는다: 검색 사이 pause 초 쉬고, 막히면 backoff 초 기다렸다 다시(tries 번).
      그래도 막히면 멈추고 어디까지 했는지 남긴다 (resume 이면 다음 실행 때 다 받은 (검색어, 기간)은 건너뜀. 오늘이 든 기간은 늘 다시).
    - split 이면 한 구간에서 100건(상한)이 꽉 찰 때 반으로 나눠 다시 물어 빠지는 기사를 줄인다(하루 단위까지).
      '인공지능' 같은 넓은 검색어는 하루에도 100건이 넘어 요청 수가 크게 늘어난다.
    progress(기간 시작, 기간 끝, 새 기사 수) 를 기간마다 부른다.
    - cooldown(초)을 주면 막혀도 멈추지 않고 그만큼 쉬었다 같은 (검색어, 기간)부터 다시 (쉴 때마다 두 배, 최대 COOLDOWN_MAX,
      제대로 받으면 처음 값으로). 없으면 예전처럼 멈춤 — 매일 수집이 한 시간씩 잠들면 안 되므로 fetch_news --since 만 씀.
      막힐 때마다 그 전까지 몇 번 받았는지 log 로 남김 (쉬는 간격을 정할 근거)
    - DB 가 잠기면 기다렸다 다시 저장(save_retry). 그래도 안 되면 locked 로 멈춤 (그 (검색어, 기간)은 다음 실행 때 다시)
    반환: {"new": 새로 저장, "requests": 요청 수, "blocked": Google 이 막아 멈췄나, "locked": DB 가 잠겨 멈췄나}"""
    until = until or date.today()
    pause = GOOGLE_PAUSE if pause is None else pause
    qs = qs or queries()
    done = _load_done() if resume else set()
    res = {"new": 0, "requests": 0, "blocked": False, "locked": False, "cooldowns": 0}
    since_block, rest = 0, cooldown

    def ask(q, x, y):
        nonlocal since_block, rest
        while True:
            try:
                got = _google(q, x, y, log, backoff, tries)
                since_block += 1
                rest = cooldown
                return got
            except Blocked as e:
                if not cooldown:
                    raise
                res["cooldowns"] += 1
                if log:
                    log(news.GOOGLE, f"{e} 그 전까지 {since_block}번 받음 → {rest / 60:.0f}분 쉬었다 '{q}' {x}부터 다시")
                since_block = 0
                time.sleep(rest)
                rest = min(rest * 2, COOLDOWN_MAX)

    try:
        for a, b in windows(since, until, step):
            n_w = 0
            for q in qs:
                key = f"{q}|{a}|{b}"
                if key in done:
                    continue
                stack = [(a, b)]
                while stack:
                    x, y = stack.pop(0)
                    got = ask(q, x, y)
                    res["requests"] += 1
                    n_w += save_retry(got, log=log)
                    time.sleep(pause * random.uniform(1 - JITTER, 1 + JITTER) if pause else 0)
                    if split and len(got) >= 100 and (y - x).days > 1:
                        mid = x + timedelta(days=(y - x).days // 2)
                        stack[:0] = [(x, mid), (mid, y)]
                if resume and b <= date.today():   # 오늘이 든 기간은 기사가 더 나오므로 다음에도 다시
                    done.add(key)
                    _save_done(done)
            res["new"] += n_w
            if progress:
                progress(a, b, n_w)
    except Blocked as e:
        res["blocked"] = True
        if log:
            log(news.GOOGLE, e)
    except DbLocked as e:
        res["locked"] = True
        if log:
            log("DB", e)
    return res


def recent(days: int = 30, today: date | None = None) -> list[dict]:
    """최근 days 일 기사 → [{title, desc, day, query}] (업계 동향 용어 뽑기 입력)"""
    from .models import NewsArticle
    since = (today or date.today()) - timedelta(days=days)
    return list(NewsArticle.objects.filter(day__gte=since).values("title", "desc", "day", "query"))
