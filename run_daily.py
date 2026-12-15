"""
작업 스케줄러가 창 없이(pythonw) 실행하는 매일 자동 수집 시작 파일

    .venv\\Scripts\\pythonw.exe run_daily.py      # schedule_task --install 이 이렇게 등록함
    .venv\\Scripts\\python.exe run_daily.py       # 직접 실행해도 됨 (화면에 진행 상황 표시)
    .venv\\Scripts\\python.exe run_daily.py --skip korail docs   # collect_daily 옵션을 그대로 넘김
    .venv\\Scripts\\pythonw.exe run_daily.py --news   # IT 뉴스 기사만 모으기 (schedule_task --news --install 이 등록, 몇 시간마다)
    .venv\\Scripts\\pythonw.exe run_daily.py --backfill   # 밀린 것 이어 받기 (schedule_task --backfill --install 이 등록, 로그인할 때)

수집 내용은 collect_daily 가 05_산출물/logs/daily_YYYYMMDD.log 에 남깁니다.
pythonw 에는 화면이 없으므로, 그 로그를 열기 전에 난 오류(설정·DB 문제 등)는
05_산출물/logs/daily_error.log 에 남깁니다.
"""
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent


# 로그인할 때 이어 받는 오래 걸리는 작업 (둘 다 멈췄다 다시 실행하면 받은 곳 다음부터)
BACKFILL = {
    "docs": ["g2b_docs", "--all-fields", "--limit", "0", "--lock", "--lock-wait", "180"],   # 제안요청서 전부
    "news": ["fetch_news", "--since", "2025-01-01", "--step", "7"],                         # 지난 기사 채우기
}


def backfill(logs: Path) -> int:
    """BACKFILL 을 동시에 따로 실행하고 둘 다 끝날 때까지 기다림 (기사 받기는 Google 이 자주 막아 기다리는 시간이 길어서
    제안요청서 받기와 나란히 돌림). 로그: 05_산출물/logs/backfill_{docs,news}_YYYYMMDD.log"""
    import subprocess
    logs.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1"}
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe" and python.with_name("python.exe").exists():
        python = python.with_name("python.exe")   # 출력을 파일로 받으려면 python.exe (창은 CREATE_NO_WINDOW 로 숨김)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    procs = []
    for name, args in BACKFILL.items():
        out = open(logs / f"backfill_{name}_{datetime.now():%Y%m%d}.log", "a", encoding="utf-8")
        out.write(f"\n===== 시작 {datetime.now():%Y-%m-%d %H:%M:%S} =====\n")
        out.flush()
        procs.append((subprocess.Popen([str(python), "manage.py", *args], cwd=BASE, env=env, stdout=out,
                                       stderr=subprocess.STDOUT, creationflags=flags), out))
    code = 0
    for p, out in procs:
        code = code or p.wait()
        out.close()
    return code


def main(argv):
    os.chdir(BASE)
    sys.path.insert(0, str(BASE))
    if sys.stdout is None or sys.stderr is None:  # pythonw: 출력할 곳이 없음
        logs = BASE / "05_산출물" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # 진행 상황은 daily_YYYYMMDD.log 에 있음
        sys.stderr = open(logs / "daily_error.log", "a", encoding="utf-8")
    if argv[:1] == ["--backfill"]:
        code = backfill(BASE / "05_산출물" / "logs")
        if code:
            sys.stderr.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] 이어 받기 중 오류 (종료 코드 {code}), backfill_*.log 확인\n")
        return code
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        import django
        django.setup()
        from django.core.management import call_command
        if argv[:1] == ["--news"]:
            call_command("fetch_news", "--no-google", *argv[1:])
        else:
            call_command("collect_daily", *argv)
    except BaseException:
        sys.stderr.write(f"\n[{datetime.now():%Y-%m-%d %H:%M:%S}] 자동 수집 오류\n{traceback.format_exc()}")
        sys.stderr.flush()
        raise


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
