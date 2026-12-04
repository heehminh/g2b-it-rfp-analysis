"""
나라장터 입찰공고·사전규격(용역) 중 정보화사업을 DB에 모음 (공고 목록 정보만. 첨부는 g2b_docs)

    python manage.py g2b_collect                          # 2025-01-01 ~ 오늘. 이미 받은 구간은 건너뛰고 이어서
    python manage.py g2b_collect --begin 20260101 --end 20261231
    python manage.py g2b_collect --kind bid --max-calls 300
    python manage.py g2b_collect --dry-run                # 받을 구간만 보기

- 구간 단위(입찰공고 7일, 사전규격 30일)로 받아 구간 하나를 통째로 저장하고 실행 기록(Run)을 남깁니다.
  Run 건수: 전체 = 그 구간 용역 공고 전체, 정보화 = 저장한 공고 (동향 비중 계산용)
- 끝난 지 7일이 안 된 구간은 매번 다시 받습니다 (변경공고, 늦게 올라온 공고). 그보다 오래된 구간은
  끝나고 7일 넘게 지나서 받은 기록이 있으면 건너뜁니다.
- API 오류(하루 호출 한도 초과 포함)가 나면 그 구간은 저장하지 않고 멈춥니다. 다음에 같은 명령으로 이어서 받습니다.
- 입찰공고 → 사전규격 순서로 받고, 정보화로 고른 공고와 번호로 이어진 공고는 분류가 빠져 있어도 함께 저장합니다.
- 담당자 이름·전화·이메일 등 개인정보는 저장하지 않습니다.
"""
import time
from datetime import date, datetime, timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from pipeline import store
from pipeline.models import Notice, Run, Source
from pipeline.sources import g2b

KIND = "g2b_collect"
WINDOW_DAYS = {"bid": g2b.BID_MAX_DAYS, "prespec": 30}
SOURCE = {"bid": Source.G2B_BID, "prespec": Source.G2B_PRESPEC}
LABEL = {"bid": "입찰공고", "prespec": "사전규격"}
FRESH_DAYS = 7          # 끝난 지 이 기간 안의 구간은 다시 받음
DEFAULT_BEGIN = "20250101"
CALLS_PER_WINDOW = {"bid": 6, "prespec": 8}  # 예상 호출 수 (--dry-run 안내용)


def ymd(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


def _merge(intervals):
    out = []
    for b, e in sorted(intervals):
        if out and b <= out[-1][1] + timedelta(days=1):
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([b, e])
    return out


def done_intervals(source: str) -> list:
    """끝나고 FRESH_DAYS 넘게 지나서 성공적으로 받은 구간들 (합쳐서)"""
    rows = Run.objects.filter(kind=KIND, source=source, status=Run.Status.OK,
                              window_begin__isnull=False, window_end__isnull=False)
    return _merge([(r.window_begin, r.window_end) for r in rows
                   if timezone.localtime(r.started).date() > r.window_end + timedelta(days=FRESH_DAYS)])


def covered(s: date, e: date, done: list) -> bool:
    return any(b <= s and e <= ee for b, ee in done)


def _bid_nos(item: dict) -> set[str]:
    return {x.strip().split("-")[0] for x in str(item.get("bidNtceNoList") or "").split(",") if x.strip()}


def pick(kind: str, items: list[dict]) -> list[dict]:
    """정보화사업 + 이미 저장된 공고와 번호로 이어진 공고"""
    if kind == "bid":
        refs = {i.get("bfSpecRgstNo") for i in items if i.get("bfSpecRgstNo")}
        linked = set(Notice.objects.filter(source=Source.G2B_PRESPEC, notice_no__in=refs)
                     .values_list("notice_no", flat=True)) if refs else set()
        return [i for i in items if g2b.is_ict_bid(i) or i.get("bfSpecRgstNo") in linked]
    nos = {i.get("bfSpecRgstNo") for i in items if i.get("bfSpecRgstNo")}
    by_prespec = set(Notice.objects.filter(source=Source.G2B_BID, prespec_no__in=nos)
                     .values_list("prespec_no", flat=True)) if nos else set()
    bids = set().union(*(_bid_nos(i) for i in items)) if items else set()
    stored_bids = set(Notice.objects.filter(source=Source.G2B_BID, notice_no__in=bids)
                      .values_list("notice_no", flat=True)) if bids else set()
    return [i for i in items if g2b.is_ict_prespec(i) or i.get("bfSpecRgstNo") in by_prespec
            or _bid_nos(i) & stored_bids]


def save_items(kind: str, items: list[dict]) -> int:
    """공고 저장 + 사업 묶기. 새로 생긴 공고 수"""
    source, new = SOURCE[kind], 0
    for it in items:
        fields = store.g2b_fields(source, it)
        if not fields["notice_no"]:
            continue
        n, created = store.upsert_notice(source, fields, g2b.sanitize(it, kind))
        store.assign_project(n)
        new += created
    return new


class Command(BaseCommand):
    help = "나라장터 입찰공고·사전규격(용역) 중 정보화사업을 DB에 모음 (구간별로 이어 받기)"

    def add_arguments(self, parser):
        parser.add_argument("--begin", default=DEFAULT_BEGIN, help=f"YYYYMMDD (기본 {DEFAULT_BEGIN})")
        parser.add_argument("--end", default="", help="YYYYMMDD (기본 오늘)")
        parser.add_argument("--kind", choices=["bid", "prespec", "both"], default="both")
        parser.add_argument("--max-calls", type=int, default=0,
                            help="이번 실행의 API 호출 상한 (0: 제한 없음). 상한에 닿으면 다음 구간 전에 멈춤")
        parser.add_argument("--force", action="store_true", help="받은 구간도 다시 받기")
        parser.add_argument("--dry-run", action="store_true", help="받을 구간만 출력")
        parser.add_argument("--sleep", type=float, default=0.5, help="구간 사이 쉬는 시간(초)")

    def handle(self, *args, **o):
        begin = ymd(o["begin"])
        end = ymd(o["end"]) if o["end"] else date.today()
        if begin > end:
            raise CommandError("--begin 이 --end 보다 늦습니다.")
        kinds = ["bid", "prespec"] if o["kind"] == "both" else [o["kind"]]

        plan = []
        for kind in kinds:
            done = [] if o["force"] else done_intervals(SOURCE[kind])
            todo = [(s, e) for s, e in g2b.windows(begin, end, WINDOW_DAYS[kind]) if not covered(s, e, done)]
            plan.append((kind, todo))
            est = len(todo) * CALLS_PER_WINDOW[kind]
            self.stdout.write(f"[{LABEL[kind]}] 받을 구간 {len(todo)}개 (예상 호출 약 {est}번)")
        if o["dry_run"]:
            for kind, todo in plan:
                for s, e in todo:
                    self.stdout.write(f"  {LABEL[kind]} {s} ~ {e}")
            return

        g2b.calls_made = 0
        totals = {"구간": 0, "전체": 0, "정보화": 0, "신규": 0}
        for kind, todo in plan:
            for s, e in todo:
                if o["max_calls"] and g2b.calls_made >= o["max_calls"]:
                    self.stdout.write(self.style.WARNING(
                        f"호출 상한 {o['max_calls']}번에 닿아 멈춥니다. 같은 명령을 다시 실행하면 이어서 받습니다."))
                    return self._summary(totals)
                if not self._window(kind, s, e, totals):
                    return self._summary(totals)
                time.sleep(o["sleep"])
        self._summary(totals)

    def _window(self, kind: str, s: date, e: date, totals: dict) -> bool:
        source = SOURCE[kind]
        before = g2b.calls_made
        try:
            items = g2b.list_bids(s, e) if kind == "bid" else g2b.list_prespecs(s, e)
        except Exception as ex:  # API 오류·네트워크 오류: 이 구간은 저장하지 않고 멈춤
            Run.objects.create(kind=KIND, source=source, window_begin=s, window_end=e, status=Run.Status.FAIL,
                               finished=timezone.now(), counts={"호출": g2b.calls_made - before},
                               message=f"{ex.__class__.__name__}: {ex}"[:1000])
            self.stdout.write(self.style.ERROR(f"{LABEL[kind]} {s} ~ {e}: 실패 — {ex}"))
            self.stdout.write("하루 호출 한도를 넘었거나 일시적인 오류일 수 있습니다. 나중에 같은 명령을 다시 실행하면 "
                              "이 구간부터 이어서 받습니다.")
            return False
        picked = pick(kind, items)
        with transaction.atomic():
            new = save_items(kind, picked)
            counts = {"전체": len(items), "정보화": len(picked), "신규": new, "호출": g2b.calls_made - before}
            Run.objects.create(kind=KIND, source=source, window_begin=s, window_end=e, status=Run.Status.OK,
                               finished=timezone.now(), counts=counts)
        totals["구간"] += 1
        totals["전체"] += len(items)
        totals["정보화"] += len(picked)
        totals["신규"] += new
        self.stdout.write(f"{LABEL[kind]} {s} ~ {e}: 전체 {len(items)} · 정보화 {len(picked)} · 신규 {new}")
        return True

    def _summary(self, totals: dict):
        self.stdout.write(self.style.SUCCESS(
            "완료: " + ", ".join(f"{k} {v}" for k, v in totals.items()) + f", API 호출 {g2b.calls_made}번"))
