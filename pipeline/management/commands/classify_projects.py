"""사업의 분야·사업유형·기관유형을 분류 규칙(pipeline.classify)으로 채움.

    python manage.py classify_projects            # 규칙 버전이 다른(또는 아직 안 한) 사업만
    python manage.py classify_projects --force    # 전부 다시
    python manage.py classify_projects --dry-run  # 저장 없이 분포만
끝나면 분야·사업유형·기관유형 분포와 '기타' 비율을 보여 줍니다.
"""
from collections import Counter

from django.core.management.base import BaseCommand
from django.db.models import Q

from pipeline.classify import RULE_VERSION, classify
from pipeline.models import Project

BATCH = 2000


class Command(BaseCommand):
    help = "사업 분류 (분야 복수·사업유형·기관유형)"

    def add_arguments(self, parser):
        parser.add_argument("--force", action="store_true", help="이미 이 규칙 버전으로 분류한 사업도 다시")
        parser.add_argument("--dry-run", action="store_true", help="저장하지 않고 분포만 보기")

    def handle(self, *args, **o):
        qs = Project.objects.all()
        if not o["force"]:
            qs = qs.filter(~Q(rule_version=RULE_VERSION))
        total = qs.count()
        self.stdout.write(f"분류할 사업 {total}개 (규칙 버전 {RULE_VERSION})")
        fields, primary, biz, org = Counter(), Counter(), Counter(), Counter()
        batch, done = [], 0
        # 먼저 다 읽어 둔다: 읽는 커서를 연 채 저장하면 다른 수집 작업이 같이 쓸 때 서로 기다리다 database is locked
        for p in list(qs.only("id", "name", "org", "demand_org")):
            r = classify(p.name, p.demand_org or p.org)
            p.fields, p.field, p.biz_type, p.org_type, p.rule_version = (
                r["fields"], r["primary_field"], r["biz_type"], r["org_type"], r["rule_version"])
            for f in r["fields"]:
                fields[f] += 1
            primary[r["primary_field"]] += 1
            biz[r["biz_type"]] += 1
            org[r["org_type"]] += 1
            batch.append(p)
            if len(batch) >= BATCH:
                done += self._save(batch, o["dry_run"])
                batch = []
        done += self._save(batch, o["dry_run"])
        self.stdout.write(f"{'(저장 안 함) ' if o['dry_run'] else ''}처리 {done}개")
        for title, c in (("분야(복수, 중복 포함)", fields), ("주 분야", primary), ("사업유형", biz), ("기관유형", org)):
            n = sum(c.values()) or 1
            self.stdout.write(f"[{title}] " + " · ".join(f"{k} {v}({v * 100 // n}%)" for k, v in c.most_common()))

    def _save(self, batch, dry):
        if batch and not dry:
            Project.objects.bulk_update(batch, ["fields", "field", "biz_type", "org_type", "rule_version"])
        return len(batch)
