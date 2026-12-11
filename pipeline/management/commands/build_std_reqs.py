"""표준 요구사항 사전 만들기 (pipeline/stdreq.py): 분야마다 여러 기관 제안요청서에 나오는 요구사항을 모아 공통 항목만 남김

    python manage.py build_std_reqs                 # ERP·경영지원·업무포털 전부
    python manage.py build_std_reqs --field ERP
    python manage.py build_std_reqs --show 예산편성   # 만든 사전에서 이름으로 찾아 보기

- 분야의 모든 사업(사업유형 가리지 않음)에서 명칭 묶음(gaps)마다 하나. 세부내용이 있는 기관이 stdreq.MIN_ORGS 곳 이상인 것만
- 다시 만들면 자동 생성(auto)은 새로 바꾸고, 검토 완료(reviewed)·쓰지 않음(hidden)은 글을 그대로 두고 기관 수만 바꿈
- 이번에 안 만들어진 auto 항목(데이터가 바뀌어 기준 미달)은 지움
"""
from django.core.management.base import BaseCommand

from pipeline import drafting, gaps, stdreq, wizard
from pipeline.classify.rules import DRAFT_FIELDS
from pipeline.models import StdRequirement


class Command(BaseCommand):
    help = "표준 요구사항 사전 만들기 (여러 제안요청서에 공통인 세부 항목)"

    def add_arguments(self, parser):
        parser.add_argument("--field", choices=DRAFT_FIELDS)
        parser.add_argument("--show", help="만든 사전에서 이름에 이 글이 든 요구사항 보기")

    def handle(self, *args, **o):
        if o["show"]:
            for e in StdRequirement.objects.filter(name__contains=o["show"])[:10]:
                self.stdout.write(f"[{e.field}] {e.category} {e.name} — 기관 {e.n_orgs}곳 ({e.get_status_display()})")
                if e.definition:
                    self.stdout.write(f"  정의: {e.definition}")
                for it in e.items:
                    self.stdout.write(f"  {'공통' if it['common'] else '선택'} {it['n']:3}곳 {'   -' if it['level'] else ' ○'} {it['text']}")
            return
        orgs = drafting._org_names()
        for field in [o["field"]] if o["field"] else DRAFT_FIELDS:
            res = gaps.common([field], "", min_biz=gaps.MIN_POOL)
            made, kept = 0, set()
            for it in res["items"]:
                if wizard.is_vague(it["key"]) or wizard.is_vague(it["name"]) or it["n_projects"] < stdreq.MIN_ORGS:
                    continue
                e = stdreq.build_entry(it["members"], orgs)
                if not e or not any(x["common"] for x in e["items"]):
                    continue   # 공통 항목이 하나도 없으면 사업마다 내용이 제각각이라 표준으로 쓸 수 없음
                counts = dict(n_projects=e["n_projects"], n_orgs=e["n_orgs"], n_with_detail=e["n_with_detail"],
                              pool_n=res["pool_n"])
                content = dict(category=e["category"], name=e["name"][:200], definition=e["definition"][:500],
                               items=e["items"], outputs=e["outputs"])
                obj = StdRequirement.objects.filter(field=field, key=it["key"]).first()
                if obj is None:
                    StdRequirement.objects.create(field=field, key=it["key"], **content, **counts)
                else:
                    for k, v in {**counts, **(content if obj.status == StdRequirement.Status.AUTO else {})}.items():
                        setattr(obj, k, v)
                    obj.save()
                kept.add(it["key"])
                made += 1
            gone, _ = (StdRequirement.objects.filter(field=field, status=StdRequirement.Status.AUTO)
                       .exclude(key__in=kept).delete())
            self.stdout.write(f"{field}: 비교 사업 {res['pool_n']}개, 표준 요구사항 {made}개 (지운 옛 자동 항목 {gone}개)")
