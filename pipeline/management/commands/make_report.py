"""월간 동향 리포트 만들기

    python manage.py make_report              # 지난달 리포트 (이미 있으면 새로 계산해 덮어씀)
    python manage.py make_report --month 2026-11
(매월 자동 생성은 collect_daily 가 지난달 것이 없을 때 한 번 만든다.)
"""
from django.core.management.base import BaseCommand, CommandError

from pipeline import report


class Command(BaseCommand):
    help = "월간 동향 리포트 만들기"

    def add_arguments(self, parser):
        parser.add_argument("--month", help="대상 월 YYYY-MM (기본: 지난달)")

    def handle(self, *args, **o):
        month = o["month"] or report.previous_month()
        try:
            report.month_start(month)
        except ValueError:
            raise CommandError("--month 는 YYYY-MM 형식이어야 합니다.")
        obj = report.generate(month)
        k = obj.data["keywords"]
        self.stdout.write(f"{month} 리포트 저장: 키워드 비교 사업 최근 {k['projects']}개 · 이전 {k['prev_projects']}개")
