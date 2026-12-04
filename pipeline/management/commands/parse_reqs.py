"""
제안요청서 텍스트에서 요구사항 표 뽑기 (DB에 넣지 않고 확인·CSV 저장용)

    python manage.py parse_reqs "<제안요청서.txt>" --csv "04_요구사항분석/요구사항_xxx.csv" --org 기관 --biz 사업명
"""
from pathlib import Path

from django.core.management.base import BaseCommand

from pipeline.docs import reqparse


class Command(BaseCommand):
    help = "제안요청서 텍스트에서 요구사항 표를 뽑아 개수 확인 / CSV 저장"

    def add_arguments(self, parser):
        parser.add_argument("src")
        parser.add_argument("--csv", help="저장할 CSV 경로")
        parser.add_argument("--org", default="")
        parser.add_argument("--biz", default="")

    def handle(self, *args, **o):
        rows = reqparse.parse(Path(o["src"]).read_text(encoding="utf-8"))
        if o["csv"]:
            reqparse.write_csv(rows, Path(o["csv"]), o["org"], o["biz"])
        self.stdout.write(f"{len(rows)}개 요구사항" + (f" -> {o['csv']}" if o["csv"] else ""))
        self.stdout.write("  " + reqparse.summary(rows))
