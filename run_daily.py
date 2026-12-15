"""
작업 스케줄러가 창 없이(pythonw) 실행하는 매일 자동 수집 시작 파일

    .venv\\Scripts\\pythonw.exe run_daily.py      # schedule_task --install 이 이렇게 등록함
    .venv\\Scripts\\python.exe run_daily.py       # 직접 실행해도 됨 (화면에 진행 상황 표시)
    .venv\\Scripts\\python.exe run_daily.py --skip korail docs   # collect_daily 옵션을 그대로 넘김
    .venv\\Scripts\\pythonw.exe run_daily.py --news   # IT 뉴스 기사만 모으기 (schedule_task --news --install 이 등록, 몇 시간마다)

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


def main(argv):
    os.chdir(BASE)
    sys.path.insert(0, str(BASE))
    if sys.stdout is None or sys.stderr is None:  # pythonw: 출력할 곳이 없음
        logs = BASE / "05_산출물" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        sys.stdout = open(os.devnull, "w", encoding="utf-8")  # 진행 상황은 daily_YYYYMMDD.log 에 있음
        sys.stderr = open(logs / "daily_error.log", "a", encoding="utf-8")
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
    main(sys.argv[1:])
