"""
등록된 HWP·HWPX·PDF 문서의 표 모양 글(Document.layout, 텍스트/<이름>.layout) 다시 만들기

    python manage.py rebuild_layouts             # 표 모양 글이 없는 문서만 (원본이 남은 것)
    python manage.py rebuild_layouts --force     # 이미 있는 것도 원본에서 다시 (서식 추가 전에 만든 것 갱신)
    python manage.py rebuild_layouts --dry-run   # 저장하지 않고 결과 수만
    python manage.py rebuild_layouts --id 12 --id 34

원본이 지워진 문서는 다시 만들 수 없다(텍스트/ 에 .layout 파일이 남아 있으면 그것을 DB 에 넣음).
"""
from collections import Counter

from django.core.management.base import BaseCommand

from pipeline import store
from pipeline.models import Document

ORDER = ("갱신", "파일에서", "같음", "있음", "실패", "원본 없음")


class Command(BaseCommand):
    help = "등록된 HWP·HWPX·PDF 문서의 표 모양 글을 원본에서 다시 만듦"

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="이미 있는 표 모양 글도 다시 만듦")
        parser.add_argument("--dry-run", action="store_true", help="저장하지 않음")
        parser.add_argument("--id", type=int, action="append", help="문서 번호 (여러 번 가능)")

    def handle(self, *args, **o):
        qs = Document.objects.order_by("id")
        if o["id"]:
            qs = qs.filter(id__in=o["id"])
        counts = Counter()
        for d in qs.iterator():
            r = store.rebuild_layout(d, force=o["force"], dry_run=o["dry_run"])
            if r == "대상 아님":
                continue
            counts[r] += 1
            if r in ("갱신", "파일에서", "실패"):
                self.stdout.write(f"  {r}: [{d.id}] {d.file_name}")
        summary = " · ".join(f"{k} {counts[k]}" for k in ORDER if counts[k])
        self.stdout.write(self.style.SUCCESS(
            f"{'(저장 안 함) ' if o['dry_run'] else ''}HWP·HWPX·PDF {sum(counts.values())}건: {summary or '없음'}"))
