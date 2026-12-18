"""IT 뉴스 기사 모으기 (NewsArticle 에 쌓음)

    python manage.py fetch_news                       # RSS 피드 전부 + Google 뉴스(검색어마다 최근 2일)
    python manage.py fetch_news --no-google           # RSS 피드만 (몇 초)
    python manage.py fetch_news --since 2026-06-01    # 지난 기사 채우기: Google 뉴스를 7일씩 나눠 검색
    python manage.py fetch_news --since 2026-11-01 --step 3 --split --query "모두의 AI" --query "피클 에이전트"
    python manage.py fetch_news --stats               # 저장된 기사 수 (월별·수집처별), 유관기관 보고서 수

RSS 를 받을 때 ITFIND 유관기관 보고서(OrgReport, 리포트 1부 용어의 근거 자료)도 함께 받는다 (sources.itfind).
    python manage.py fetch_news --org-since 2025-01-01   # 지난 유관기관 보고서 채우기 (ITFIND 웹 목록 + 상세 요약, 몇 시간)
    python manage.py fetch_news --pipc-since 2025-01-01  # 지난 개인정보위 보도자료 채우기 (누리집 목록, 1분쯤)

피드는 최근 기사만 주므로(어떤 곳은 그날 것만) 하루 여러 번 받는 것이 좋다:
매일 자동 수집(collect_daily)에 들어 있고, 따로 'schedule_task --install-news' 로 몇 시간마다 돌릴 수 있다.
검색어는 articles.SEEDS + 관리 화면에서 '승인'한 업계 동향 용어.
"""
from collections import Counter
from datetime import date

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Count
from django.db.models.functions import TruncMonth

from ... import articles
from ...models import NewsArticle, OrgReport


class Command(BaseCommand):
    help = "IT 뉴스 기사를 모아 저장 (RSS + Google 뉴스 검색)"

    def add_arguments(self, parser):
        parser.add_argument("--no-google", action="store_true", help="Google 뉴스 검색은 하지 않음")
        parser.add_argument("--days", type=int, default=None,
                            help="평소 수집 때 Google 뉴스에서 볼 최근 일수 (기본: 마지막 수집 뒤로 빠진 날까지, 2~14일)")
        parser.add_argument("--since", help="지난 기사 채우기 시작일 YYYY-MM-DD (Google 뉴스 검색)")
        parser.add_argument("--until", help="지난 기사 채우기 끝일 (기본 오늘)")
        parser.add_argument("--step", type=int, default=7, help="지난 기사 채우기 때 한 번에 물을 기간(일, 기본 7)")
        parser.add_argument("--split", action="store_true", help="한 기간에 100건이 꽉 차면 반으로 나눠 다시 물음 (요청 수 늘어남)")
        parser.add_argument("--query", action="append", help="검색어 직접 지정 (여러 번 가능). 없으면 기본 검색어 전부")
        parser.add_argument("--pause", type=float, default=articles.GOOGLE_PAUSE, help="검색 사이 쉬는 초 (기본 %(default)s)")
        parser.add_argument("--cooldown", type=int, default=30, metavar="분",
                            help="지난 기사 채우기 중 Google 이 막으면 쉴 시간(분, 기본 %(default)s). 쉴 때마다 두 배, 최대 2시간. 0 이면 막힐 때 멈춤")
        parser.add_argument("--restart", action="store_true", help="지난 기사 채우기를 처음부터 (다 받은 기간 기록 무시)")
        parser.add_argument("--stats", action="store_true", help="저장된 기사 수만 보기")
        parser.add_argument("--org-since", help="지난 유관기관 보고서 채우기 시작일 YYYY-MM-DD (ITFIND 웹 목록, 끝일은 --until)")
        parser.add_argument("--pipc-since", help="지난 개인정보위 보도자료 채우기 시작일 YYYY-MM-DD (누리집 목록, 끝일은 --until)")

    def handle(self, *a, **o):
        if o["stats"]:
            return self.stats()
        log = lambda name, e: self.stderr.write(f"[{name}] 받지 못함: {e}")
        if o["org_since"]:
            return self.org_backfill(o["org_since"], o["until"], log)
        if o["pipc_since"]:
            return self.pipc_backfill(o["pipc_since"], o["until"], log)
        if o["since"]:
            try:
                since = date.fromisoformat(o["since"])
                until = date.fromisoformat(o["until"]) if o["until"] else None
            except ValueError:
                raise CommandError("날짜는 YYYY-MM-DD 로 적어 주세요.")
            qs = o["query"] or articles.queries()
            # 같은 채우기가 둘 돌면 Google 에 두 배로 물어 더 막힘 (로그인 때 자동 이어 받기 + 손으로 실행 등)
            from .collect_daily import Lock, log_dir
            lock = Lock(log_dir() / "news_backfill.lock")
            if not lock.acquire():
                self.stdout.write(self.style.WARNING("다른 지난 기사 채우기가 이미 실행 중이라 건너뜁니다."))
                return
            try:
                self.stdout.write(f"지난 기사 채우기: {since} ~ {until or date.today()}, 검색어 {len(qs)}개, {o['step']}일씩"
                                  + (f", 막히면 {o['cooldown']}분부터 쉬었다 계속" if o["cooldown"] else ""))
                r = articles.backfill(since, until, o["step"], qs, log, split=o["split"], pause=o["pause"], resume=not o["restart"],
                                      cooldown=o["cooldown"] * 60 or None,
                                      progress=lambda a, b, k: self.stdout.write(f"  {a} ~ {b}  새 기사 {k:,}건", ending="\n") or self.stdout.flush())
            finally:
                lock.release()
            msg = f"새로 저장 {r['new']:,}건 (요청 {r['requests']:,}번) · 전체 {NewsArticle.objects.count():,}건"
            if r.get("locked"):
                self.stdout.write(self.style.WARNING(msg + " — 다른 작업이 DB 를 오래 써서 멈췄습니다. 나중에 같은 명령을 다시 실행하면 이어서 받습니다."))
            elif r["blocked"]:
                self.stdout.write(self.style.WARNING(msg + " — Google 이 막아서 멈췄습니다. 나중에 같은 명령을 다시 실행하면 이어서 받습니다."))
            else:
                self.stdout.write(self.style.SUCCESS(msg))
            return
        r = articles.collect(o["days"], google=not o["no_google"], log=log)
        self.stdout.write(self.style.SUCCESS(
            f"받은 기사: 피드 {r['feeds']:,}건 · Google 뉴스 {r['google']:,}건 → 새로 저장 {r['new']:,}건 "
            f"(전체 {NewsArticle.objects.count():,}건) · 유관기관 보고서 새로 {r['reports']:,}건 (전체 {OrgReport.objects.count():,}건)"
            + (" — Google 이 막아서 일부만 받음" if r["blocked"] else "")))

    def org_backfill(self, since, until, log):
        from ... import orgreports
        try:
            since = date.fromisoformat(since)
            until = date.fromisoformat(until) if until else None
        except ValueError:
            raise CommandError("날짜는 YYYY-MM-DD 로 적어 주세요.")
        self.stdout.write(f"지난 유관기관 보고서 채우기: {since} ~ {until or date.today()} (이미 있는 것은 건너뜀)")
        r = orgreports.backfill(since, until, log=log, progress=lambda p, i, n, k: (
            self.stdout.write(f"  {p} {i}/{n} 쪽  새로 {k}건"), self.stdout.flush()))
        msg = (f"목록에서 본 보고서 {r['listed']:,}건 → 새로 저장 {r['new']:,}건 (요청 {r['requests']:,}번) · "
               f"전체 {OrgReport.objects.count():,}건")
        if r["stopped"]:
            self.stdout.write(self.style.WARNING(msg + " — 요청이 잇따라 실패해 멈췄습니다. 같은 명령을 다시 실행하면 이어서 받습니다."))
        else:
            self.stdout.write(self.style.SUCCESS(msg))

    def pipc_backfill(self, since, until, log):
        from ...sources import pipc
        try:
            since = date.fromisoformat(since)
            until = date.fromisoformat(until) if until else None
        except ValueError:
            raise CommandError("날짜는 YYYY-MM-DD 로 적어 주세요.")
        self.stdout.write(f"지난 개인정보위 보도자료 채우기: {since} ~ {until or date.today()} (이미 있는 것은 건너뜀)")
        r = pipc.backfill(since, until, save=lambda items: articles.save_retry(items, log=log),
                          progress=lambda p, day, k: (self.stdout.write(f"  {p}쪽 ({day} 까지)  새로 {k}건"), self.stdout.flush()))
        self.stdout.write(self.style.SUCCESS(f"목록 {r['pages']}쪽에서 {r['listed']:,}건 → 새로 저장 {r['new']:,}건 · "
                                             f"전체 {NewsArticle.objects.count():,}건"))

    def stats(self):
        self.stdout.write(f"전체 {NewsArticle.objects.count():,}건")
        for r in NewsArticle.objects.annotate(m=TruncMonth("day")).values("m").annotate(n=Count("id")).order_by("m"):
            self.stdout.write(f"  {r['m']:%Y-%m}  {r['n']:>7,}건")
        src = Counter(NewsArticle.objects.values_list("source", flat=True))
        self.stdout.write("수집처: " + ", ".join(f"{k} {v:,}" for k, v in src.most_common()))
        self.stdout.write(f"유관기관 보고서(ITFIND) {OrgReport.objects.count():,}건")
        for r in OrgReport.objects.annotate(m=TruncMonth("day")).values("m").annotate(n=Count("id")).order_by("m"):
            self.stdout.write(f"  {r['m']:%Y-%m}  {r['n']:>7,}건")
