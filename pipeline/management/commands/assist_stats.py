"""초안 세부내용을 어떻게 채웠는지 비율 보기 (매핑 우선, 못 찾으면 AI 보조)

    python manage.py assist_stats             # 최근 30일 동안 저장한 요구사항
    python manage.py assist_stats --days 90

'AI 보조' 비율이 계속 높으면(예: 절반 이상) 매핑이 자주 빗나간다는 뜻:
아래 'AI 보조로 쓴 요구사항 이름'을 보고 비슷한 요구사항 목록(용어 사전·문체 기준)을 보강한다.
"""
from datetime import timedelta

from django.core.management.base import BaseCommand
from django.db.models import Count
from django.utils import timezone

from pipeline.models import Assist, DraftItem


class Command(BaseCommand):
    help = "초안 세부내용 출처(매핑·규칙 변환·AI 보조·직접 작성) 비율"

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=30, help="최근 며칠 (기본 30)")

    def handle(self, *args, **o):
        since = timezone.now() - timedelta(days=o["days"])
        qs = DraftItem.objects.filter(updated__gte=since).exclude(assist="")
        counts = dict(qs.values_list("assist").annotate(n=Count("id")))
        total = sum(counts.values())
        self.stdout.write(f"최근 {o['days']}일 동안 저장한 요구사항 {total}개 (출처가 기록된 것만)")
        if not total:
            self.stdout.write("아직 기록이 없습니다. 초안 화면에서 요구사항을 저장하면 쌓입니다.")
            return
        for value, label in Assist.choices:
            n = counts.get(value, 0)
            self.stdout.write(f"  {label:<16} {n:>4}개  {n / total:6.1%}")
        ai = counts.get(Assist.AI, 0)
        self.stdout.write(f"AI 보조 비율: {ai / total:.1%}")
        names = list(qs.filter(assist=Assist.AI).values_list("name", flat=True).distinct()[:20])
        if names:
            self.stdout.write("AI 보조로 쓴 요구사항 이름 (매핑 보강 후보): " + " / ".join(names))
