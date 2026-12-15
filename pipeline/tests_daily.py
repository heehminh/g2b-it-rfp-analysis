"""매일 자동 수집(collect_daily)과 작업 스케줄러 등록(schedule_task) — 실제 수집·등록 없이 확인"""
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from django.core.management import call_command, load_command_class
from django.core.management.base import CommandError
from django.test import TestCase

from .management.commands import collect_daily, schedule_task
from .models import Run
from .tests import StaffMixin


class FakeSteps:
    """collect_daily 가 부르는 하위 명령을 대신함. fail 에 든 명령은 오류를 냄"""

    def __init__(self, fail=(), g2b_runs=()):
        self.calls, self.fail, self.g2b_runs = [], set(fail), g2b_runs

    def __call__(self, cmd, *args, stdout=None, stderr=None):
        self.calls.append((cmd, list(args)))
        stdout.write(f"{cmd} 실행\n")
        if cmd == "g2b_collect":
            for status, new in self.g2b_runs:
                Run.objects.create(kind="g2b_collect", source="g2b_bid", status=status, counts={"신규": new})
        if cmd in self.fail:
            raise RuntimeError(f"{cmd} 접속 실패")


class CollectDailyTests(StaffMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.logs = Path(self.tmp.name) / "logs"
        self.logs.mkdir()
        p = mock.patch.object(collect_daily, "log_dir", return_value=self.logs)
        p.start()
        self.addCleanup(p.stop)

    def run_daily(self, fake, *args):
        out = io.StringIO()
        with mock.patch.object(collect_daily, "call_command", fake):
            call_command("collect_daily", *args, stdout=out)
        return out.getvalue()

    def test_steps_in_order_and_home_shows_result(self):
        fake = FakeSteps(g2b_runs=[(Run.Status.OK, 5), (Run.Status.OK, 2)])
        out = self.run_daily(fake, "--docs-limit", "7")
        self.assertEqual([c for c, _ in fake.calls], ["g2b_collect", "korail_rfps", "g2b_docs", "classify_projects", "hot_terms",
                                                          "embed_requirements"])
        self.assertEqual(fake.calls[2][1], ["--all-fields", "--limit", "7", "--lock"])
        run = Run.objects.get(kind="daily")
        self.assertEqual(run.status, Run.Status.OK)
        self.assertEqual(run.counts["나라장터 새 공고"], 7)
        self.assertIsNotNone(run.finished)
        log = next(self.logs.glob("daily_*.log")).read_text(encoding="utf-8")
        self.assertIn("korail_rfps 실행", log)  # 하위 명령 출력도 로그에 남음
        self.assertIn("korail_rfps 실행", out)
        r = self.client.get("/")
        self.assertContains(r, "나라장터 새 공고 7건")
        self.assertContains(r, 'class="st-ok">성공<')

    def test_failed_step_does_not_stop_others(self):
        fake = FakeSteps(fail={"korail_rfps"})
        out = self.run_daily(fake)
        self.assertEqual([c for c, _ in fake.calls], ["g2b_collect", "korail_rfps", "g2b_docs", "classify_projects", "hot_terms",
                                                          "embed_requirements"])
        run = Run.objects.get(kind="daily")
        self.assertEqual(run.status, Run.Status.PARTIAL)
        self.assertIn("코레일 제안요청서: 실패 RuntimeError: korail_rfps 접속 실패", run.message)
        self.assertIn("Traceback", out)

    def test_g2b_stopped_midway_is_partial(self):
        fake = FakeSteps(g2b_runs=[(Run.Status.OK, 3), (Run.Status.FAIL, 0)])
        self.run_daily(fake)
        run = Run.objects.get(kind="daily")
        self.assertEqual(run.status, Run.Status.PARTIAL)
        self.assertTrue(run.counts["단계"]["나라장터 공고"].startswith("일부"))
        self.assertEqual(run.counts["나라장터 새 공고"], 3)

    def test_all_failed_and_skip(self):
        fake = FakeSteps(fail={"g2b_collect", "g2b_docs"})
        self.run_daily(fake, "--skip", "korail", "classify", "hot", "embed")
        self.assertEqual([c for c, _ in fake.calls], ["g2b_collect", "g2b_docs"])
        self.assertEqual(Run.objects.get(kind="daily").status, Run.Status.FAIL)

    def test_skips_while_another_run_holds_lock(self):
        held = collect_daily.Lock(self.logs / "collect_daily.lock")
        self.assertTrue(held.acquire())
        self.addCleanup(held.release)
        fake = FakeSteps()
        out = self.run_daily(fake)
        self.assertIn("건너뜁니다", out)
        self.assertEqual(fake.calls, [])
        self.assertFalse(Run.objects.filter(kind="daily").exists())
        held.release()
        self.run_daily(fake)  # 풀리면 다시 실행됨
        self.assertEqual(len(fake.calls), 6)

    def test_old_logs_removed(self):
        old = self.logs / "daily_20000101.log"
        old.write_text("x", encoding="utf-8")
        keep = self.logs / "daily_error.log"
        keep.write_text("x", encoding="utf-8")
        self.run_daily(FakeSteps(), "--skip", "g2b", "korail", "docs", "classify", "hot", "embed")
        self.assertFalse(old.exists())
        self.assertTrue(keep.exists())

    def test_step_arguments_match_real_commands(self):
        """하위 명령이 실제로 받는 옵션인지 (실행하지 않고 인자만 해석)"""
        cmd = collect_daily.Command()
        defaults = vars(cmd.create_parser("manage.py", "collect_daily").parse_args([]))
        steps = cmd.steps(defaults)
        self.assertEqual(len(steps), 6)
        for _, _, name, args in steps:
            parser = load_command_class("pipeline", name).create_parser("manage.py", name)
            parser.parse_args(args)  # 모르는 옵션이면 SystemExit/CommandError

    def test_home_without_runs(self):
        self.assertContains(self.client.get("/"), "아직 실행 기록이 없습니다")


@unittest.skipUnless(sys.platform == "win32", "Windows 작업 스케줄러")
class ScheduleTaskTests(TestCase):
    def ps(self, *args, returncode=0, stdout="", stderr=""):
        done = subprocess.CompletedProcess([], returncode, stdout, stderr)
        with mock.patch.object(schedule_task.subprocess, "run", return_value=done) as run:
            out = io.StringIO()
            call_command("schedule_task", *args, stdout=out)
        return run, out.getvalue()

    def test_install_builds_script(self):
        run, out = self.ps("--install", "--time", "06:45")
        cmd = run.call_args.args[0]
        self.assertEqual(cmd[:4], ["powershell", "-NoProfile", "-NonInteractive", "-Command"])
        script = cmd[4]
        for part in ("Register-ScheduledTask -TaskName 'RFP-Trend-Daily'", "-Daily -At '06:45'",
                     "-StartWhenAvailable", "-MultipleInstances IgnoreNew", "run_daily.py", "-Force"):
            self.assertIn(part, script)
        self.assertNotIn("-Password", script)  # 비밀번호를 저장하지 않음
        self.assertIn("매일 06:45", out)

    def test_print_does_not_register(self):
        run, out = self.ps("--print", "--time", "08:00")
        run.assert_not_called()
        self.assertIn("Register-ScheduledTask", out)
        self.assertIn("-Daily -At '08:00'", out)

    def test_bad_time_rejected_without_calling(self):
        with mock.patch.object(schedule_task.subprocess, "run") as run:
            with self.assertRaises(CommandError):
                call_command("schedule_task", "--install", "--time", "7:5")
        run.assert_not_called()

    def test_quote(self):
        self.assertEqual(schedule_task.ps_quote("C:\\a b\\it's"), "'C:\\a b\\it''s'")

    def test_not_registered_message(self):
        with self.assertRaisesMessage(CommandError, "등록되어 있지 않습니다"):
            self.ps("--remove", returncode=1, stderr="Unregister-ScheduledTask : 'RFP-Trend-Daily'... 개체가 없습니다.\n"
                    "    + CategoryInfo          : ObjectNotFound: (RFP-Trend-Daily:String)\n"
                    "    + FullyQualifiedErrorId : CmdletizationQuery_NotFound_TaskName,Unregister-ScheduledTask")
        with self.assertRaisesMessage(CommandError, "작업 스케줄러 오류"):  # 그 밖의 오류는 그대로 보여 줌
            self.ps("--status", returncode=1, stderr="Access is denied. + FullyQualifiedErrorId : HRESULT 0x80070005")

    def test_status_and_run_now(self):
        run, out = self.ps("--status", stdout="상태 : Ready\n")
        self.assertIn("Get-ScheduledTaskInfo", run.call_args.args[0][4])
        self.assertIn("상태 : Ready", out)
        run, out = self.ps("--run-now")
        self.assertIn("Start-ScheduledTask -TaskName 'RFP-Trend-Daily'", run.call_args.args[0][4])

    def test_backfill_task_runs_at_logon_without_time_limit(self):
        run, out = self.ps("--backfill", "--install")
        script = run.call_args.args[0][4]
        for part in ("Register-ScheduledTask -TaskName 'RFP-Trend-Backfill'", "-AtLogOn", "$t.Delay = 'PT5M'",
                     "run_daily.py\" --backfill", "-ExecutionTimeLimit (New-TimeSpan -Seconds 0)",
                     "-MultipleInstances IgnoreNew"):
            self.assertIn(part, script)
        self.assertNotIn("-Password", script)
        self.assertIn("로그인할 때", out)
        with self.assertRaises(CommandError):
            self.ps("--backfill", "--news", "--status")


class RunDailyBackfillTests(unittest.TestCase):
    """run_daily.py --backfill: 제안요청서 전부·지난 기사 채우기를 나란히 실행하고 둘 다 기다림"""

    def test_starts_both_and_waits(self):
        import tempfile
        from pathlib import Path
        import run_daily
        started = []

        class P:
            def __init__(self, cmd, **kw):
                started.append(cmd)
                self.kw = kw

            def wait(self):
                return 0

        with tempfile.TemporaryDirectory() as d, mock.patch("subprocess.Popen", P):
            self.assertEqual(run_daily.backfill(Path(d)), 0)
            logs = sorted(p.name.split("_")[1] for p in Path(d).glob("backfill_*.log"))
        self.assertEqual(logs, ["docs", "news"])
        self.assertEqual([c[2:4] for c in started], [["g2b_docs", "--all-fields"], ["fetch_news", "--since"]])
        self.assertIn("--lock", started[0])   # 매일 수집의 제안요청서 단계와 겹치지 않게
