"""
DB에 모은 나라장터 공고 중 중점 분야(ERP·경영지원·업무포털·정보계, 정보시스템 구축·컨설팅) 건의 제안요청서를 받아 텍스트·요구사항 저장

    python manage.py g2b_docs --list-only           # 받을 공고만 보기
    python manage.py g2b_docs --limit 20            # 최근 공고부터 20건
    python manage.py g2b_docs --all-fields --limit 50   # 중점 분야가 아닌 정보화 공고도
    python manage.py g2b_docs --notice R25BK00554056    # 이 공고만 (분야와 무관)
    python manage.py g2b_docs --all-fields --limit 0 --lock   # 남은 정보화 공고 전부 (오래 걸림, 멈추면 다시 실행하면 이어 받음)
    (PC 를 켤 때 자동으로 이어 받기: python manage.py schedule_task --backfill --install)

- 같은 공고번호는 가장 큰 차수만 받고, 취소공고는 건너뜁니다.
- 이미 요구사항이 저장된 사업은 건너뜁니다 (사전규격·입찰공고에 같은 제안요청서가 두 번 들어가지 않게).
- 파일 이름이 제안요청서·과업지시서·시방서 등인 것만 받습니다 (사전규격은 응답 헤더의 파일명을 보고 판단).
- 받자마자 텍스트를 뽑아 DB에 넣습니다 (보안 프로그램이 원본을 지워도 남음). 파일 사이 1초씩 쉽니다.
- 받기를 마친 공고는 '첨부 확인' 시각을 남겨 다시 받지 않습니다.
  네트워크·서버 일시 오류면 남기지 않아 다음에 다시 시도하고, 없는 파일(4xx)·깨진 문서처럼 다시 해도 같은 오류는
  남겨서 매일 같은 공고가 앞자리를 차지하지 않게 합니다.
"""
import http.client
import re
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
CHUNK = 500
LOCK_POLL = 30   # --lock-wait 때 몇 초마다 다시 볼지


def ymd(s: str) -> date:
    return datetime.strptime(s, "%Y%m%d").date()


BUILD = re.compile(r"구축|고도화|개발|재구축|전환|ISP|ISMP|BPR|PMO|차세대|도입")
MAINT = re.compile(r"유지\s*(?:보수|관리)|운영|인력\s*지원|운용|견적|점검|임차|라이[선센]스")


def priority(n: Notice, files: list[str]) -> int:
    """받을 순서 점수 (높을수록 먼저). 제안요청서가 있을 가능성이 큰 공고를 앞에 둠.
    - 사전규격: 규격문서가 목록 응답에 바로 들어 있고 제안요청서가 올라오는 단계 → 가산
    - 입찰공고: 첨부 파일명이 제안요청서형이면 크게 가산, 아니면 감점 (파일명은 수집 때 저장해 둔 원본에 있음)
    - 제목이 구축·고도화 성격이면 가산, 유지보수·인력지원 성격이면 감점"""
    score = 0
    if n.source == Source.G2B_PRESPEC:
        score += 50
    elif any(g2b.is_rfp_file(f) for f in files):
        score += 40
    else:
        score -= 100
    if BUILD.search(n.title or ""):
        score += 20
    if MAINT.search(n.title or ""):
        score -= 30
    return score


def candidates(since: date, all_fields: bool, include_no_rfp: bool = False) -> tuple[list[Notice], list[Notice]]:
    """(받을 공고: 제안요청서 가능성 높은 순·같은 점수면 최신순,
    받을 필요 없어 확인만 표시할 공고: 낮은 차수·취소공고·요구사항이 이미 있는 사업의 공고)
    입찰공고인데 첨부 파일명에 제안요청서형이 없으면 기본으로 뺍니다 (확인 표시는 남기지 않음: --include-no-rfp 로 받을 수 있음).
    같은 사업의 공고가 여럿이면 점수가 가장 높은 하나만 앞에 둡니다."""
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
    # 요구사항이 이미 저장된 사업 (같은 제안요청서를 다시 받지 않게 미리 뺌: 받을 수(limit)를 헛되이 쓰지 않도록)
    done = set(Requirement.objects.filter(project__isnull=False).values_list("project_id", flat=True).distinct())
    todo, skip = [], []
    for n in rows:
        if (n.project_id in done or n.source == Source.G2B_BID
                and ((n.notice_ord or "") < top.get(n.notice_no, "") or n.pk in cancelled)):
            skip.append(n)
        else:
            todo.append(n)
    # 입찰공고 첨부 파일명은 원본(raw)에 있음 → 받을 후보 중 입찰공고 것만 읽음
    bid_pks = [n.pk for n in todo if n.source == Source.G2B_BID]
    names = {}
    for i in range(0, len(bid_pks), CHUNK):  # SQLite 변수 개수 한도 때문에 나눠 읽음
        for pk, raw in Notice.objects.filter(pk__in=bid_pks[i:i + CHUNK]).values_list("pk", "raw"):
            names[pk] = [raw.get(f"ntceSpecFileNm{j}") or "" for j in range(1, 11)]
    scored = [(priority(n, names.get(n.pk, [])), n) for n in todo]
    if not include_no_rfp:
        scored = [(sc, n) for sc, n in scored if sc > -50]
    scored.sort(key=lambda t: (-t[0], -(t[1].posted.toordinal() if t[1].posted else 0), -t[1].pk))
    seen, ranked = set(), []
    for sc, n in scored:  # 같은 사업은 가장 앞선 하나만
        if n.project_id:
            if n.project_id in seen:
                continue
            seen.add(n.project_id)
        ranked.append(n)
    return ranked, skip


def by_number(numbers: list[str]) -> list[Notice]:
    """공고번호로 직접 지정한 공고 (입찰공고는 번호마다 가장 큰 차수 하나)"""
    best: dict[str, Notice] = {}
    rows = (Notice.objects.filter(source__in=[Source.G2B_BID, Source.G2B_PRESPEC], notice_no__in=numbers)
            .defer("raw").order_by("notice_no", "-notice_ord"))
    for n in rows:
        best.setdefault(n.notice_no, n)
    return [best[no] for no in numbers if no in best]


def transient(e: Exception) -> bool:
    """다시 시도하면 될 수 있는 오류인지 (네트워크·서버 일시 오류·DB 잠김)"""
    if isinstance(e, urllib.error.HTTPError):  # URLError 의 하위 클래스라 먼저 확인
        return e.code >= 500 or e.code in (408, 429)
    return isinstance(e, (urllib.error.URLError, TimeoutError, ConnectionError,
                          http.client.HTTPException, OperationalError))


def folder_for(n: Notice):
    no = f"{n.notice_no}-{n.notice_ord}" if n.notice_ord else n.notice_no
    posted = f"{n.posted:%Y%m%d}" if n.posted else "00000000"
    return settings.RFP_DIR / "나라장터" / safe_name(safe_name(f"{posted}_{no}_{n.title}")[:100])


class Command(BaseCommand):
    help = "나라장터 중점 분야 공고의 제안요청서 받기 → 텍스트 추출 → 요구사항 저장"

    def add_arguments(self, parser):
        parser.add_argument("--since", default=DEFAULT_SINCE, help=f"이 날 이후 게시된 공고만 (기본 {DEFAULT_SINCE})")
        parser.add_argument("--limit", type=int, default=20, help="이번에 처리할 최대 공고 수 (기본 20)")
        parser.add_argument("--all-fields", action="store_true", help="중점 분야가 아닌 정보화 공고도 받기")
        parser.add_argument("--list-only", action="store_true", help="받을 공고만 출력")
        parser.add_argument("--include-no-rfp", action="store_true",
                            help="입찰공고 첨부 파일명에 제안요청서형이 없는 공고도 받기 (기본은 뺌)")
        parser.add_argument("--lock", action="store_true",
                            help="다른 받기(--lock)가 실행 중이면 건너뜀 (매일 수집·한꺼번에 받기가 같은 공고를 겹쳐 받지 않게)")
        parser.add_argument("--lock-wait", type=int, default=0, metavar="분",
                            help="--lock 일 때 다른 받기가 끝나기를 최대 몇 분 기다릴지 (기본 0: 바로 건너뜀)")
        parser.add_argument("--notice", nargs="*", metavar="공고번호",
                            help="이 공고번호만 받음 (중점 분야 여부·이미 확인했는지와 무관, 같은 번호는 가장 큰 차수)")

    def handle(self, *args, **o):
        if o["lock"] and not o["list_only"]:
            from pipeline.management.commands.collect_daily import Lock, log_dir
            lock = Lock(log_dir() / "g2b_docs.lock")
            waited = 0
            while not lock.acquire() and waited < o["lock_wait"] * 60:
                time.sleep(LOCK_POLL)
                waited += LOCK_POLL
            if not lock.f:
                self.stdout.write("다른 제안요청서 받기가 실행 중이라 이번에는 건너뜁니다.")
                return
            try:
                return self._run(o)
            finally:
                lock.release()
        return self._run(o)

    def _run(self, o):
        if o["notice"]:
            todo, skip = by_number(o["notice"]), []
            missing = set(o["notice"]) - {n.notice_no for n in todo}
            if missing:
                self.stderr.write("DB에 없는 공고번호: " + ", ".join(sorted(missing)))
        else:
            todo, skip = candidates(ymd(o["since"]), o["all_fields"], o["include_no_rfp"])
        self.stdout.write(f"받을 공고 {len(todo)}건 (이번에 최대 {o['limit']}건), 낮은 차수·취소공고·요구사항 있는 사업 {len(skip)}건은 건너뜀")
        if o["list_only"]:
            for n in todo[:o["limit"] or None]:
                self.stdout.write(f"  {n.posted} {n.get_source_display()} {n.notice_no} {n.title}")
            return
        skip_pks = [n.pk for n in skip]
        for i in range(0, len(skip_pks), CHUNK):
            Notice.objects.filter(pk__in=skip_pks[i:i + CHUNK]).update(docs_checked=timezone.now())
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
