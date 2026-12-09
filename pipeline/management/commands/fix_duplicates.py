"""같은 내용 문서(사본) 표시를 바로잡는 1회용 명령.

예전에는 공고일이 더 이른 같은 문서가 나중에 들어오면 둘 다 원본으로 남아 요구사항이 두 번 저장됐다.
같은 사업·같은 내용(SHA-256) 문서 묶음마다 원본을 다시 정하고, 사본이 된 문서의 요구사항을 지우고,
요구사항이 없는 원본은 파싱한다. 여러 번 돌려도 결과는 같다.

    python manage.py fix_duplicates [--dry-run]
"""
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Count

from pipeline import store
from pipeline.models import Document


class Command(BaseCommand):
    help = "같은 사업·같은 내용 문서의 원본을 공고일이 가장 이른 것으로 다시 정함"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="바꿀 묶음만 보여 주고 저장하지 않음")

    def handle(self, *args, dry_run=False, **opts):
        groups = (Document.objects.exclude(sha256="").filter(notice__project__isnull=False)
                  .values("notice__project_id", "sha256").annotate(n=Count("id")).filter(n__gt=1))
        fixed = removed = 0
        for g in groups:
            with transaction.atomic():
                before = list(Document.objects.filter(sha256=g["sha256"], notice__project_id=g["notice__project_id"])
                              .values_list("pk", "duplicate_of_id", "requirements__id").distinct())
                n_reqs = len({r for _, _, r in before if r})
                demoted = store.settle_duplicates(g["notice__project_id"], g["sha256"])
                originals = list(Document.objects.filter(sha256=g["sha256"], notice__project_id=g["notice__project_id"],
                                                         duplicate_of__isnull=True))
                for d in originals:
                    if not d.requirements.exists():
                        store.parse_document(d, force=True)
                after = Document.objects.filter(sha256=g["sha256"], notice__project_id=g["notice__project_id"]) \
                    .values_list("requirements__id", flat=True)
                changed = bool(demoted) or n_reqs != len([r for r in after if r])
                if changed:
                    fixed += 1
                    removed += n_reqs - len([r for r in after if r])
                    self.stdout.write(f"사업#{g['notice__project_id']} 문서 {sorted({p for p, _, _ in before})} → 원본 #{originals[0].pk}"
                                      f" (사본이 된 문서 {[d.pk for d in demoted]})")
                if dry_run:
                    transaction.set_rollback(True)
        verb = "바꿀" if dry_run else "바로잡은"
        self.stdout.write(f"{verb} 묶음 {fixed}개, 줄어든 요구사항 {removed}개" + (" (저장 안 함)" if dry_run else ""))
