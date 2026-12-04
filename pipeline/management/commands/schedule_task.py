"""
Windows 작업 스케줄러에 매일 자동 수집(collect_daily) 등록·확인·삭제

    python manage.py schedule_task --install               # 매일 07:30 (로그인해 있을 때, 꺼져 있었으면 켜진 뒤 바로)
    python manage.py schedule_task --install --time 12:10
    python manage.py schedule_task --status                # 마지막 실행·결과·다음 실행
    python manage.py schedule_task --run-now               # 지금 한 번 실행
    python manage.py schedule_task --remove
    python manage.py schedule_task --print                 # 등록할 스크립트만 보기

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


def ps_quote(s: str) -> str:
    return "'" + str(s).replace("'", "''") + "'"


def install_script(time: str) -> str:
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if not pythonw.exists():
        pythonw = Path(sys.executable)
    script = settings.BASE_DIR / "run_daily.py"
    arg = f'"{script}"'
    return "\n".join([
        f"$a = New-ScheduledTaskAction -Execute {ps_quote(pythonw)} -Argument {ps_quote(arg)} "
        f"-WorkingDirectory {ps_quote(settings.BASE_DIR)}",
        f"$t = New-ScheduledTaskTrigger -Daily -At {ps_quote(time)}",
        "$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew "
        "-ExecutionTimeLimit (New-TimeSpan -Hours 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
        f"Register-ScheduledTask -TaskName {ps_quote(TASK)} -Action $a -Trigger $t -Settings $s "
        f"-Description {ps_quote('정보화사업 동향: 나라장터·코레일 자동 수집 (python manage.py collect_daily)')} -Force | Out-Null",
        f"Get-ScheduledTask -TaskName {ps_quote(TASK)} | Get-ScheduledTaskInfo | "
        "Select-Object TaskName, NextRunTime | Format-List",
    ])


STATUS = (f"$t = Get-ScheduledTask -TaskName {ps_quote(TASK)} -ErrorAction Stop; "
          "$i = $t | Get-ScheduledTaskInfo; "
          "[pscustomobject]@{상태=$t.State; 마지막실행=$i.LastRunTime; 결과코드=$i.LastTaskResult; 다음실행=$i.NextRunTime} "
          "| Format-List")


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
        parser.add_argument("--time", default="07:30", help="매일 실행 시각 HH:MM (기본 07:30)")

    def handle(self, *args, **o):
        if sys.platform != "win32":
            raise CommandError("Windows 작업 스케줄러용입니다. 다른 OS에서는 cron 으로 collect_daily 를 실행하세요.")
        if o["install"] or o["print"]:
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", o["time"]):
                raise CommandError("--time 은 HH:MM 형식입니다 (예: 07:30).")
            if o["print"]:
                self.stdout.write(install_script(o["time"]))
                return
            r = powershell(install_script(o["time"]))
            done = f"등록했습니다: 매일 {o['time']} '{TASK}'"
        elif o["status"]:
            r = powershell(STATUS)
            done = ""
        elif o["run_now"]:
            r = powershell(f"Start-ScheduledTask -TaskName {ps_quote(TASK)}")
            done = "시작했습니다. 결과는 05_산출물/logs/daily_YYYYMMDD.log 에서 확인하세요."
        else:
            r = powershell(f"Unregister-ScheduledTask -TaskName {ps_quote(TASK)} -Confirm:$false")
            done = f"삭제했습니다: '{TASK}'"
        if r.returncode != 0:
            msg = (r.stderr or r.stdout).strip()
            # 오류 문장은 Windows 언어마다 달라서 언어와 무관한 오류 ID로 확인
            if "CmdletizationQuery_NotFound" in msg or "ObjectNotFound" in msg:
                raise CommandError(f"'{TASK}' 작업이 등록되어 있지 않습니다. --install 로 등록하세요.")
            raise CommandError(f"작업 스케줄러 오류 (회사 보안 정책으로 막혔을 수 있음):\n{msg[:800]}")
        if r.stdout.strip():
            self.stdout.write(r.stdout.strip())
        if done:
            self.stdout.write(self.style.SUCCESS(done))
