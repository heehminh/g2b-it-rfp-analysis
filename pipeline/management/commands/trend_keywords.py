"""동향 키워드: IT 용어 사전의 용어가 사업에서 몇 건 나오는지 집계

    python manage.py trend_keywords                # 월별
    python manage.py trend_keywords --by year --top 10
용어는 pipeline/glossary.py 의 기본 사전 + 99_참고자료/IT용어사전.csv (용어,별칭|별칭,분류)
"""
import csv

from django.conf import settings
from django.core.management.base import BaseCommand

from ... import glossary


class Command(BaseCommand):
    help = "IT 용어 사전 기준 동향 키워드 집계 (사업 단위)"

    def add_arguments(self, parser):
        parser.add_argument("--by", choices=["month", "year"], default="month")
        parser.add_argument("--top", type=int, default=0, help="많은 순 상위 N개만 (기본 전체)")
        parser.add_argument("--csv", action="store_true", help="05_산출물/동향_키워드.csv 로도 저장")

    def handle(self, *a, **o):
        rows = glossary.keyword_trend(settings.BASE_DIR, o["by"])
        if o["top"]:
            rows = rows[:o["top"]]
        if not rows:
            self.stdout.write("사전의 용어가 나온 사업이 없습니다.")
            return
        periods = sorted({p for r in rows for p in r[3]})
        for term, cat, n, per in rows:
            self.stdout.write(f"{term:<12}{cat:<8}{n:>5}건  " + " ".join(f"{p}:{per[p]}" for p in sorted(per)))
        if o["csv"]:
            out = settings.BASE_DIR / "05_산출물" / "동향_키워드.csv"
            out.parent.mkdir(parents=True, exist_ok=True)
            with open(out, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f)
                w.writerow(["용어", "분류", "전체", *periods])
                for term, cat, n, per in rows:
                    w.writerow([term, cat, n, *(per.get(p, 0) for p in periods)])
            self.stdout.write(self.style.SUCCESS(f"저장: {out}"))
