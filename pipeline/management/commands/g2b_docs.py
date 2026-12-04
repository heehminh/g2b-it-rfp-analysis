"""
DB에 모은 나라장터 공고 중 중점 분야(ERP·경영지원·업무포털) 건의 제안요청서를 받아 텍스트·요구사항 저장

    python manage.py g2b_docs --list-only           # 받을 공고만 보기
    python manage.py g2b_docs --limit 20            # 최근 공고부터 20건
    python manage.py g2b_docs --all-fields --limit 50   # 중점 분야가 아닌 정보화 공고도

- 같은 공고번호는 가장 큰 차수만 받고, 취소공고는 건너뜁니다.
- 이미 요구사항이 저장된 사업은 건너뜁니다 (사전규격·입찰공고에 같은 제안요청서가 두 번 들어가지 않게).
- 파일 이름이 제안요청서·과업지시서·시방서 등인 것만 받습니다 (사전규격은 응답 헤더의 파일명을 보고 판단).
- 받자마자 텍스트를 뽑아 DB에 넣습니다 (보안 프로그램이 원본을 지워도 남음). 파일 사이 1초씩 쉽니다.
- 받기를 마친 공고는 '첨부 확인' 시각을 남겨 다시 받지 않습니다.
  네트워크·서버 일시 오류면 남기지 않아 다음에 다시 시도하고, 없는 파일(4xx)·깨진 문서처럼 다시 해도 같은 오류는
  남겨서 매일 같은 공고가 앞자리를 차지하지 않게 합니다.
"""
import http.client
import time
import urllib.error
from datetime import date, datetime

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import OperationalError
from django.db.models import Max
from django.utils import timezone

from pipeline import store
from pipeline.models import Notice, Requirement, Run, Source
from pipeline.sources import g2b
from pipeline.sources.http import download, download_if, safe_name

DEFAULT_SINCE = "20250101"
DELAY = 1.0


def ymd(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


def candidates(since: date, all_fields: bool) -> tuple[list[Notice], list[Notice]]:
    """(받을 공고 최신순, 받을 필요 없어 확인만 표시할 공고: 낮은 차수·취소공고)"""
    # 공고가 많으므로(수만 건) 분야 고르기는 DB에서, 원본(raw)은 실제로 받을 때만 읽음
    qs = (Notice.objects.filter(source__in=[Source.G2B_BID, Source.G2B_PRESPEC], docs_checked__isnull=True,
                                posted__gte=since).defer("raw").order_by("-posted", "-pk"))
    if not all_fields:
        qs = qs.filter(title__iregex=g2b.FOCUS.pattern).exclude(title__iregex=g2b.FOCUS_EXCLUDE.pattern)
    rows = list(qs)
    cancelled = set(qs.filter(source=Source.G2B_BID, raw__ntceKindNm__icontains="취소").values_list("pk", flat=True))
    # 공고번호별 가장 큰 차수 (DB 전체 기준: 받을 목록 밖의 변경공고도 반영)
    top = dict(Notice.objects.filter(source=Source.G2B_BID).values("notice_no")
               .annotate(m=Max("notice_ord")).values_list("notice_no", "m"))
    todo, skip = [], []
    for n in rows:
        if n.source == Source.G2B_BID and ((n.notice_ord or "") < top.get(n.notice_no, "") or n.pk in cancelled):
            skip.append(n)
        else:
            todo.append(n)
    return todo, skip


def transient(e: Exception) -> bool:
    """다시 시도하면 될 수 있는 오류인지 (네트워크·서버 일시 오류·DB 잠김)"""
    if isinstance(e, urllib.error.HTTPError):  # URLError 의 하위 클래스라 먼저 확인
        return e.code >= 500 or e.code in (408, 429)
    return isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError,
                          http.client.HTTPException, OperationalError))


def folder_for(n: Notice):
    no = f"{n.notice_no}-{n.notice_ord}" if n.notice_ord else n.notice_no
    posted = f"{n.posted:%Y%m%d}" if n.posted else "00000000"
    return settings.RFP_DIR / "나라장터" / safe_name(f"{posted}_{no}_{n.title}")[:100]


class Command(BaseCommand):
    help = "나라장터 중점 분야 공고의 제안요청서 받기 → 텍스트 추출 → 요구사항 저장"

    def add_arguments(self, parser):
        parser.add_argument("--since", default=DEFAULT_SINCE, help=f"이 날 이후 게시된 공고만 (기본 {DEFAULT_SINCE})")
        parser.add_argument("--limit", type=int, default=20, help="이번에 처리할 최대 공고 수 (기본 20)")
        parser.add_argument("--all-fields", action="store_true", help="중점 분야가 아닌 정보화 공고도 받기")
        parser.add_argument("--list-only", action="store_true", help="받을 공고만 출력")

    def handle(self, *args, **o):
        todo, skip = candidates(ymd(o["since"]), o["all_fields"])
        self.stdout.write(f"받을 공고 {len(todo)}건 (이번에 최대 {o['limit']}건), 낮은 차수·취소공고 {len(skip)}건은 건너뜀")
        if o["list_only"]:
            for n in todo[:o["limit"] or None]:
                self.stdout.write(f"  {n.posted} {n.get_source_display()} {n.notice_no} {n.title}")
            return
        Notice.objects.filter(pk__in=[n.pk for n in skip]).update(docs_checked=timezone.now())
        todo = todo[:o["limit"]] if o["limit"] else todo

        run = Run.objects.create(kind="g2b_docs", source="g2b")
        counts = {"대상": len(todo), "받음": 0, "파일 없음": 0, "건너뜀": 0, "실패": 0, "파일": 0, "요구사항": 0}
        lines = []
        for n in todo:
            try:
                status, msg, nfiles, nreq = self._one(n)
            except Exception as e:  # 한 건 실패해도 다음 건 계속
                again = transient(e)
                if not again:  # 다시 해도 같은 오류: 확인 표시를 남겨 다음 날 다른 공고를 받게 함
                    n.docs_checked = timezone.now()
                    n.save(update_fields=["docs_checked"])
                status, nfiles, nreq = "실패", 0, 0
                msg = f"{e.__class__.__name__}: {e}" + (" (다음에 다시 시도)" if again else " (다시 받지 않음)")
            counts[status] += 1
            counts["파일"] += nfiles
            counts["요구사항"] += nreq
            line = f"{n.posted} {n.notice_no} {n.title[:40]} → {msg}"
            lines.append(line)
            self.stdout.write(line)
        run.finished = timezone.now()
        run.counts = counts
        run.status = Run.Status.OK if not counts["실패"] else (
            Run.Status.PARTIAL if counts["실패"] < len(todo) else Run.Status.FAIL)
        run.message = "\n".join(lines)[:20000]
        run.save()
        self.stdout.write(self.style.SUCCESS("완료: " + ", ".join(f"{k} {v}" for k, v in counts.items())))

    def _one(self, n: Notice) -> tuple[str, str, int, int]:
        if n.project_id and Requirement.objects.filter(project_id=n.project_id).exists():
            n.docs_checked = timezone.now()
            n.save(update_fields=["docs_checked"])
            return "건너뜀", "같은 사업의 요구사항이 이미 있음", 0, 0
        folder = folder_for(n)
        is_bid = n.source == Source.G2B_BID
        links = g2b.bid_doc_links(n.raw) if is_bid else g2b.prespec_doc_links(n.raw)
        saved = []
        for i, url, name in links:
            if is_bid:
                if not g2b.is_rfp_file(name):
                    continue
                path = download(url, folder / "원본", i, name)
            else:
                path, name = download_if(url, folder / "원본", i, g2b.is_rfp_file)
            if path:
                store.extract_now(path, folder / "텍스트")
                saved.append(path)
            time.sleep(DELAY)
        if not saved:
            n.docs_checked = timezone.now()
            n.save(update_fields=["docs_checked"])
            return "파일 없음", f"제안요청서로 보이는 첨부 없음 (첨부 {len(links)}개)", 0, 0
        docs, nreq = store.ingest_folder(n, folder)
        n.docs_checked = timezone.now()
        n.save(update_fields=["docs_checked"])
        texts = sum(1 for d in docs if d.text)
        return "받음", f"파일 {len(saved)}개(텍스트 {texts}) · " + (f"요구사항 {nreq}개" if nreq else "요구사항 표 없음"), \
            len(saved), nreq
