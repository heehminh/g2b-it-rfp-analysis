"""
등록된 제안요청서로 장 나누기(rfpdoc.outline) 정확도 재기 — 저장하지 않음

    python manage.py check_outlines           # 수만
    python manage.py check_outlines --list    # 장을 못 찾았거나 개요·요구사항 장이 빠진 문서와 찾은 장 제목

구분: 완전(장 3개 이상 + 개요·요구사항 장 있음) / 일부(장 3개 이상, 개요나 요구사항 장 없음) /
실패(장 3개 미만 → 마법사는 표준 양식으로 대신함). 같은 내용 문서(duplicate_of)는 한 번만 셈.
규칙을 바꿀 때 전후로 돌려 '완전'이 줄어든 문서가 없는지 본다.
"""
from collections import Counter

from django.core.management.base import BaseCommand

from pipeline import rfpdoc
from pipeline.models import Document


def grade(secs) -> str:
    if len(secs) < 3:
        return "실패"
    kinds = {s["kind"] for s in secs}
    return "완전" if {"overview", "requirements"} <= kinds else "일부"


class Command(BaseCommand):
    help = "등록된 제안요청서로 장 나누기 정확도를 잼"

    def add_arguments(self, parser):
        parser.add_argument("--list", action="store_true", help="완전이 아닌 문서 목록")

    def handle(self, *args, **o):
        qs = (Document.objects.filter(kind=Document.Kind.RFP, duplicate_of__isnull=True).exclude(text="")
              .order_by("id").only("id", "file_name", "text", "layout"))
        count, rows = Counter(), []
        for d in qs.iterator():
            secs = rfpdoc.outline(d.layout or d.text)
            g = grade(secs)
            count[g] += 1
            if g != "완전":
                rows.append((g, d.id, d.file_name, [s["title"] for s in secs]))
        total = sum(count.values()) or 1
        if o["list"]:
            for g, i, name, titles in sorted(rows, key=lambda r: (r[0] != "실패", r[1])):
                self.stdout.write(f"[{g}] {i} {name}\n      {titles[:12]}")
        self.stdout.write(" · ".join(f"{g} {count[g]}건 ({count[g] * 100 / total:.1f}%)" for g in ("완전", "일부", "실패"))
                          + f" / 전체 {sum(count.values())}건")
