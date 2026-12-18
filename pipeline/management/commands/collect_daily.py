"""
매일 자동 수집 (작업 스케줄러가 실행): 나라장터 공고 → 코레일 제안요청서 → 나라장터 제안요청서 → 사업 분류 → 업계 동향 용어(IT 뉴스)

    python manage.py collect_daily                 # 전체
    python manage.py collect_daily --docs-limit 300 # 제안요청서를 하루 300건까지 (기본 200)
    python manage.py collect_daily --skip korail
    python manage.py schedule_task --install       # 매일 실행 등록 (schedule_task 참고)

- 단계마다 따로 실행해서 한 단계가 실패해도 다음 단계는 계속합니다.
- 나라장터 공고(g2b_collect)는 받은 구간을 건너뛰므로 PC가 며칠 꺼져 있었어도 빠진 날을 이어서 받습니다.
  하루 호출 한도에 걸리면 멈췄다가 다음 날 이어서 받습니다.
- 제안요청서(g2b_docs)는 정보화 공고 전체(--all-fields)에서 하루 --docs-limit 건씩 받습니다 (남은 과거 공고도 날마다 조금씩).
  한꺼번에 받기(g2b_docs --lock)가 실행 중이면 이 단계는 건너뜁니다.
- 업계 동향 용어(hot_terms)는 IT 뉴스 기사(RSS + Google 뉴스)를 모아 저장하고, 최근 30일 기사에서 용어를 새로 뽑아 갱신합니다
  (사람이 '제외'한 용어는 그대로 둠).
- 이미 실행 중이면(이전 실행이 길어진 경우) 바로 끝납니다.
- 기록: 실행 기록(Run, 작업 'daily')과 05_산출물/logs/daily_YYYYMMDD.log (60일 지난 로그는 지움)
"""
import time
import traceback
from datetime import date, datetime, timedelta

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from pipeline import hotterms, report
from pipeline.models import Run

LOG_DIR_NAME = ("05_산출물", "logs")
KEEP_LOG_DAYS = 60


def log_dir():
    d = settings.BASE_DIR.joinpath(*LOG_DIR_NAME)
    d.mkdir(parents=True, exist_ok=True)
    return d


class Tee:
    """화면(또는 pythonw 로그)과 날짜별 로그 파일에 함께 씀"""

    def __init__(self, *outs):
        self.outs = [o for o in outs if o is not None]

    def write(self, s):
        for o in self.outs:
            o.write(s)
            o.flush()
        return len(s)

    def flush(self):
        for o in self.outs:
            o.flush()

    def isatty(self):  # 로그 파일에 색 코드가 섞이지 않게
        return False


class Lock:
    """다른 수집이 실행 중이면 잡지 못함. 프로세스가 끝나면(비정상 종료 포함) 운영체제가 풀어 줌"""

    def __init__(self, path):
        self.path, self.f = path, None

    def acquire(self) -> bool:
        self.f = open(self.path, "a+")
        try:
            try:
                import msvcrt
                self.f.seek(0)  # 잠그는 위치(첫 1바이트)를 release 와 맞춤
                msvcrt.locking(self.f.fileno(), msvcrt.LK_NBLCK, 1)
            except ImportError:  # Windows 가 아니면
                import fcntl
                fcntl.flock(self.f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.f.close()
            self.f = None
            return False
        return True

    def release(self):
        if self.f:
            try:
                import msvcrt
                self.f.seek(0)
                msvcrt.locking(self.f.fileno(), msvcrt.LK_UNLCK, 1)
            except (ImportError, OSError):
                pass
            self.f.close()
            self.f = None


class Command(BaseCommand):
    help = "매일 자동 수집 (나라장터 공고 → 코레일 제안요청서 → 나라장터 제안요청서)"

    def add_arguments(self, parser):
        parser.add_argument("--docs-limit", type=int, default=200, help="나라장터 제안요청서 하루 최대 건수 (기본 200)")
        parser.add_argument("--max-calls", type=int, default=900, help="나라장터 API 하루 호출 상한 (기본 900)")
        parser.add_argument("--korail-days", type=int, default=60, help="코레일 사전공개를 며칠 전부터 볼지 (기본 60)")
        parser.add_argument("--skip", nargs="*", default=[], choices=["g2b", "korail", "docs", "classify", "hot", "embed"], help="건너뛸 단계")

    def steps(self, o) -> list[tuple[str, str, str, list]]:
        """(키, 이름, 명령, 인자)"""
        korail_begin = (date.today() - timedelta(days=o["korail_days"])).strftime("%Y%m%d")
        return [s for s in [
            ("g2b", "나라장터 공고", "g2b_collect", ["--max-calls", str(o["max_calls"])]),
            ("korail", "코레일 제안요청서", "korail_rfps", ["--begin", korail_begin]),
            ("docs", "나라장터 제안요청서", "g2b_docs", ["--all-fields", "--limit", str(o["docs_limit"]), "--lock"]),
            # 새로 들어온 사업의 분야·사업유형 (안 하면 유지보수 사업이 동향 리포트 2부에 섞이고 분야가 비어 '기타'로 셈)
            ("classify", "사업 분류", "classify_projects", []),
            ("hot", "IT 뉴스 기사·업계 동향 용어", "hot_terms", []),   # 기사 모으기(fetch_news) 포함
            # 하루 최대 8,000개 (약 16분, 제안요청서 200건이면 요구사항 약 5,000개). 처음 전체 색인은 따로: python manage.py embed_requirements
            ("embed", "요구사항 검색 색인", "embed_requirements", ["--limit", "8000"]),
        ] if s[0] not in o["skip"]]

    def handle(self, *args, **o):
        logs = log_dir()
        lock = Lock(logs / "collect_daily.lock")
        if not lock.acquire():
            self.stdout.write("다른 자동 수집이 실행 중이라 이번에는 건너뜁니다.")
            return
        logfile = open(logs / f"daily_{date.today():%Y%m%d}.log", "a", encoding="utf-8")
        out = Tee(self.stdout._out, logfile)
        run = Run.objects.create(kind="daily", source="all")
        results, failed, report_result = {}, 0, ""
        try:
            out.write(f"\n===== 자동 수집 시작 {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
            for key, name, cmd, args in self.steps(o):
                out.write(f"\n--- {name} ({cmd} {' '.join(args)}) ---\n")
                started = timezone.now()
                try:
                    call_command(cmd, *args, stdout=out, stderr=out)
                    results[name] = "완료"
                except Exception as e:  # 한 단계가 실패해도 다음 단계 진행
                    failed += 1
                    results[name] = f"실패 {e.__class__.__name__}: {e}"[:300]
                    out.write(traceback.format_exc())
                if key == "g2b":  # 호출 한도 등으로 중간에 멈췄는지
                    stopped = Run.objects.filter(kind="g2b_collect", started__gte=started, status=Run.Status.FAIL)
                    if stopped.exists() and results[name] == "완료":
                        results[name] = "일부 (API 오류·호출 한도로 멈춤, 다음 실행에 이어서)"
            out.write("\n--- 월간 동향 리포트 (지난달 것이 없으면 만듦, 이번 달 것이 있으면 다시 셈) ---\n")
            try:
                made = report.ensure_monthly()
                report_result = f"{made.month} 생성" if made else "이미 있음"
                cur = report.refresh_current()          # T-6: 이번 달(진행 중) 리포트가 있으면 오늘 자료로 숫자만 다시 셈
                if cur:
                    report_result += f" · {cur.month} 진행 중 리포트 새로 계산"
            except Exception as e:  # 리포트 실패는 수집 결과(성공·실패 판정)에 넣지 않고 따로 적는다
                report_result = f"실패 {e.__class__.__name__}: {e}"[:300]
                out.write(traceback.format_exc())
            # 업계 동향 용어 화면은 계산에 약 8초 걸리므로, 수집으로 문서·용어가 바뀐 뒤 미리 계산해 둔다 (실패해도 화면에서 다시 계산)
            out.write("\n--- 업계 동향 용어 화면 미리 계산 ---\n")
            try:
                t0 = time.time()
                hotterms.find_in_rfps_cached()
                out.write(f"완료 ({time.time() - t0:.1f}초)\n")
            except Exception:
                out.write(traceback.format_exc())
            new = sum((r.counts or {}).get("신규", 0)
                      for r in Run.objects.filter(kind="g2b_collect", started__gte=run.started, status=Run.Status.OK))
            run.counts = {"단계": results, "나라장터 새 공고": new, "월간 리포트": report_result}
            partial = failed or any(v.startswith("일부") for v in results.values())
            run.status = Run.Status.OK if not partial else (
                Run.Status.FAIL if failed == len(results) else Run.Status.PARTIAL)
            run.message = "\n".join(f"{k}: {v}" for k, v in results.items())
            out.write(f"\n===== 끝 {datetime.now():%H:%M:%S} · " + " / ".join(f"{k} {v}" for k, v in results.items())
                      + f" · 나라장터 새 공고 {new}건 =====\n")
        finally:
            run.finished = timezone.now()
            if run.status == Run.Status.RUNNING:
                run.status = Run.Status.FAIL
            run.save()
            logfile.close()
            lock.release()
            self._cleanup(logs)

    @staticmethod
    def _cleanup(logs):
        limit = date.today() - timedelta(days=KEEP_LOG_DAYS)
        for f in [*logs.glob("daily_*.log"), *logs.glob("backfill_*_*.log")]:   # 이어 받기 로그(run_daily --backfill)도
            try:
                if datetime.strptime(f.stem[-8:], "%Y%m%d").date() < limit:
                    f.unlink()
            except ValueError:
                continue
