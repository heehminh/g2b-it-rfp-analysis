"""
Windows 작업 스케줄러에 매일 자동 수집(collect_daily) 등록·확인·삭제

    python manage.py schedule_task --install               # 매일 07:30 (로그인해 있을 때, 꺼져 있었으면 켜진 뒤 바로)
    python manage.py schedule_task --install --time 12:10
    python manage.py schedule_task --status                # 마지막 실행·결과·다음 실행
    python manage.py schedule_task --run-now               # 지금 한 번 실행
    python manage.py schedule_task --remove
    python manage.py schedule_task --print                 # 등록할 스크립트만 보기
    python manage.py schedule_task --news --install        # IT 뉴스 기사만 3시간마다 모으기 (피드는 최근 기사만 줘서 하루 1번이면 빠짐)
    python manage.py schedule_task --news --install --every 2 --time 06:00
    python manage.py schedule_task --news --status | --run-now | --remove
    python manage.py schedule_task --backfill --install    # 로그인할 때(5분 뒤) 밀린 것 이어 받기: 제안요청서 전부 + 지난 기사 채우기
    python manage.py schedule_task --backfill --status | --run-now | --remove   # 다 받은 뒤엔 --remove 해도 됨

- 창 없이(pythonw) 저장소의 run_daily.py 를 실행합니다. 결과는 05_산출물/logs/daily_YYYYMMDD.log 와
  관리자 화면 '실행 기록'(작업 daily)에서 봅니다.
- 현재 Windows 사용자로, 로그인해 있을 때만 실행됩니다 (비밀번호를 저장하지 않음).
- PC가 꺼져 있어 시간을 놓치면 켜진 뒤 바로 실행하고, 이전 실행이 아직 돌고 있으면 새로 시작하지 않습니다.
"""
import re
import subprocess
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

TASK = "RFP-Trend-Daily"
TASK_NEWS = "RFP-Trend-News"
TASK_BACKFILL = "RFP-Trend-Backfill"
BACKFILL_DELAY = "PT5M"   # 로그인하고 5분 뒤 (매일 수집이 먼저 시작하게)


def ps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def install_script(time: str, news: bool = False, every: int = 3, backfill: bool = False) -> str:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    script = settings.BASE_DIR / "run_daily.py"
    arg = f'"{script}"' + (" --backfill" if backfill else " --news" if news else "")
    task = TASK_BACKFILL if backfill else TASK_NEWS if news else TASK
    if backfill:   # 로그인할 때마다. 둘 다 오래 걸리므로 시간 제한 없음(0)
        trigger = ("$t = New-ScheduledTaskTrigger -AtLogOn -User ([Security.Principal.WindowsIdentity]::GetCurrent().Name); "
                   f"$t.Delay = {ps_quote(BACKFILL_DELAY)}")
    elif news:
        trigger = (f"$t = New-ScheduledTaskTrigger -Once -At {ps_quote(time)} "
                   f"-RepetitionInterval (New-TimeSpan -Hours {int(every)})")
    else:
        trigger = f"$t = New-ScheduledTaskTrigger -Daily -At {ps_quote(time)}"
    limit = "(New-TimeSpan -Seconds 0)" if backfill else "(New-TimeSpan -Hours 4)"
    desc = ("정보화사업 동향: 밀린 것 이어 받기 (g2b_docs --all-fields --limit 0 --lock + fetch_news --since 2025-01-01)"
            if backfill else
            "정보화사업 동향: IT 뉴스 기사 모으기 (python manage.py fetch_news --no-google)" if news
            else "정보화사업 동향: 나라장터·코레일 자동 수집 (python manage.py collect_daily)")
    return "\n".join([
        f"$a = New-ScheduledTaskAction -Execute {ps_quote(pythonw)} -Argument {ps_quote(arg)} "
        f"-WorkingDirectory {ps_quote(settings.BASE_DIR)}",
        trigger,
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew "
        f"-ExecutionTimeLimit {limit} -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"Register-ScheduledTask -TaskName {ps_quote(task)} -Action $a -Trigger $t -Settings $s "
        f"-Description {ps_quote(desc)} -Force | Out-Null",
        f"Get-ScheduledTask -TaskName {ps_quote(task)} | Get-ScheduledTaskInfo | "
        "Select-Object TaskName, NextRunTime | Format-List",
    ])


def status_script(task: str = TASK) -> str:
    return (f"$t = Get-ScheduledTask -TaskName {ps_quote(task)} -ErrorAction Stop; "
            "$i = $t | Get-ScheduledTaskInfo; "
            "[pscustomobject]@{상태=$t.State; 마지막실행=$i.LastRunTime; 결과코드=$i.LastTaskResult; 다음실행=$i.NextRunTime} "
            "| Format-List")


STATUS = status_script()


def powershell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                           "[Console]::OutputEncoding = [Text.Encoding]::UTF8; " + script],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


class Command(BaseCommand):
    help = "Windows 작업 스케줄러에 매일 자동 수집 등록·확인·삭제"

    def add_arguments(self, parser):
        g = parser.add_mutually_exclusive_group(required=True)
        g.add_argument("--install", action="store_true", help="매일 실행 등록 (이미 있으면 바꿈)")
        g.add_argument("--status", action="store_true", help="등록 상태와 마지막 실행 결과")
        g.add_argument("--run-now", action="store_true", help="지금 한 번 실행")
        g.add_argument("--remove", action="store_true", help="등록 삭제")
        g.add_argument("--print", action="store_true", help="등록할 PowerShell 스크립트만 출력 (등록하지 않음)")
        parser.add_argument("--time", default="07:30", help="매일 실행 시각 HH:MM (기본 07:30). --news 면 첫 실행 시각")
        parser.add_argument("--news", action="store_true", help="매일 자동 수집 대신 'IT 뉴스 기사 모으기' 작업을 다룸")
        parser.add_argument("--every", type=int, default=3, help="--news 작업을 몇 시간마다 (기본 3)")
        parser.add_argument("--backfill", action="store_true",
                            help="'밀린 것 이어 받기' 작업(로그인할 때: 제안요청서 전부 + 지난 기사 채우기)을 다룸")

    def handle(self, *args, **o):
        if sys.platform != "win32":
            raise CommandError("Windows 작업 스케줄러용입니다. 다른 OS에서는 cron 으로 collect_daily 를 실행하세요.")
        if o["news"] and o["backfill"]:
            raise CommandError("--news 와 --backfill 은 함께 쓸 수 없습니다.")
        task = TASK_BACKFILL if o["backfill"] else TASK_NEWS if o["news"] else TASK
        if not 1 <= o["every"] <= 24:
            raise CommandError("--every 는 1~24 시간입니다.")
        if o["install"] or o["print"]:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", o["time"]):
                raise CommandError("--time 은 HH:MM 형식입니다 (예: 07:30).")
            if o["print"]:
                self.stdout.write(install_script(o["time"], o["news"], o["every"], o["backfill"]))
                return
            r = powershell(install_script(o["time"], o["news"], o["every"], o["backfill"]))
            done = (f"등록했습니다: 로그인할 때(5분 뒤) '{task}' · 기록은 05_산출물/logs/backfill_*_YYYYMMDD.log" if o["backfill"]
                    else f"등록했습니다: {o['time']} 부터 {o['every']}시간마다 '{task}'" if o["news"]
                    else f"등록했습니다: 매일 {o['time']} '{task}'")
        elif o["status"]:
            r = powershell(status_script(task))
            done = ""
        elif o["run_now"]:
            r = powershell(f"Start-ScheduledTask -TaskName {ps_quote(task)}")
            done = "시작했습니다. 결과는 05_산출물/logs/daily_YYYYMMDD.log 에서 확인하세요."
        else:
            r = powershell(f"Unregister-ScheduledTask -TaskName {ps_quote(task)} -Confirm:$false")
            done = f"삭제했습니다: '{task}'"
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            # 오류 문장은 Windows 언어마다 달라서 언어와 무관한 오류 ID로 확인
            if "CmdletizationQuery_NotFound" in msg or "ObjectNotFound" in msg:
                raise CommandError(f"'{task}' 작업이 등록되어 있지 않습니다. --install 로 등록하세요.")
            raise CommandError(f"작업 스케줄러 오류 (회사 보안 정책으로 막혔을 수 있음):\n{msg[:800]}")
        if r.stdout.strip():
            self.stdout.write(r.stdout.strip())
        if done:
            self.stdout.write(self.style.SUCCESS(done))
